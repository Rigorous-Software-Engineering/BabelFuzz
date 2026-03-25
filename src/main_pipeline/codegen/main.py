import ast
import copy
import traceback
import random

from .utils import *
from src.main_pipeline.intermediate_representation import ir_ast, store_ir, store_unparsed_ir, execute_code, evaluate_statement, ValueOutOfRangeError, test_ir_program
from src.global_utils import config, global_random

def process_create_seed(program_path, human_readable_path, random_seed, run_tests):
    try:
        log = create_seed(
            output_path=program_path,
            random_seed=random_seed,
            human_readable_path=human_readable_path,
            run_tests=run_tests)
        return ("success", program_path, log)
    except Exception as e:
        # print(traceback.format_exc())
        return ("error", program_path, f"Error during program creation:\n\t{e}")

def create_seeds(output_paths, human_readable_paths, run_tests = False):
    args = []
    for program_path, human_readable_path in zip(output_paths, human_readable_paths):
        random_seed = global_random.r.randint(0,config.get("RANDOM_RANGE"))
        args.append((program_path, human_readable_path, random_seed, run_tests))

    logs = {
        "successes": {},
        "errors": {},
    }

    for arg in args:
        status, prog_path, result_value = process_create_seed(*arg)
        if status == "success":
            logs["successes"][prog_path] = result_value
        else:
            logs["errors"][prog_path] = result_value
        logs[prog_path] = result_value

    return logs


def create_seed(output_path, random_seed, human_readable_path = None, run_tests = False):
    """
    Creates a new seed program at the specified <output_path>.
    Optionally dumps a python representation of the program at the specified <human_readable_path>.
    If <run_tests> is True, programs are checked in the following ways:
        - Over/Underflows are checked.
        - Loop bounds are checked against the global max loop iterations constant.
        - Tracked values of variables are checked against actual values during execution.
    """

    # create new random object for the codegen instance
    local_random = random.Random(random_seed)
    codegen = Codegen(local_random)

    logs = []

    # generate program in AST form
    module = None
    final_state = None
    try:
        module, final_state = codegen.main(lines=config.get("NUM_SEED_LINES"))
    except RecursionError:
        logs.append("Recursion Error. Trying again...")
        # generate a different seed, otherwise we'll get the same error again
        new_seed = local_random.randint(0,config.get("RANDOM_RANGE"))
        return create_seed(output_path=output_path, random_seed=new_seed, human_readable_path=human_readable_path, run_tests=run_tests)
    except Exception:
        raise Exception(f"Error while generating program: {traceback.format_exc()}")
    
    # add metadata
    ir_ast.add_parent_attributes(module)

    # add random seed (used e.g. when choosing compiler options to use for this program)
    module.random_seed = random_seed

    # dump ast to specified path
    store_ir(module, output_path)
    logs.append(f"created program at path {output_path}")

    # store program as python program for debugging
    if human_readable_path != None:
        try:
            store_unparsed_ir(module, human_readable_path)
            logs.append(f"stored human-readable version of program at path {human_readable_path}")
        except Exception as e:
            raise Exception(f"Error while storing human-readable AST: {traceback.format_exc()}")

    # run some sanity checks (check for over/underflows, loop bounds, correct variable value tracking)
    if run_tests:
        try:
            test_ir_program(module, final_state)
            logs.append("tests successful")
        except Exception as e:
            raise Exception(f"Error during tests: {traceback.format_exc()}")
    
    return logs

def create_body(input_state, lines, random_seed, already_used_names = None):
    """Given the input state, create the specified amount of lines. Returns the generated AST nodes as a list."""
    # create new random object for the codegen instance
    local_random = random.Random(random_seed)
    codegen = Codegen(local_random, already_used_names)

    nodes = None
    try:
        nodes, _ = codegen.generate_body(current_state=input_state, max_lines=lines)
    except RecursionError:
        # generate a different seed, otherwise we'll get the same error again
        new_seed = local_random.randint(0,config.get("RANDOM_RANGE"))
        return create_body(input_state, lines, new_seed)
    except Exception:
        raise Exception(f"Error while generating program: {traceback.format_exc()}")
    
    return nodes

class Codegen():
    local_random = None
    
    # keep track of used variable names so we don't accidentally shadow variables
    var_names = None

    def __init__(self, local_random, var_names = None):
        # local random generator
        self.local_random = local_random
        if var_names == None: var_names = []
        self.var_names = var_names

    def gen_assignment(self, state):
        """
        Randomly generate a fresh variable assignment or a reassignment
        Returns the name of the assigned variable 
        and the string representation of the whole assignment as a dictionary
        """
        if len(state['variables']) == 0:
            return self.gen_fresh_assignment(state)
        else:
            # choose between fresh assignment and reassignment based on probabilities in config
            probs = config.get("VAR_GEN_PROB")
            # bias choice which type of array assignment to generate according to the config
            weights = [probs["NEW_VAR"], probs["REASSIGN_VAR"]]
            choices = [self.gen_fresh_assignment, self.gen_reassignment]
            return self.local_random.choices(population=choices, weights=weights, k=1)[0](state)
    
    def gen_fresh_assignment(self, state):
        """
        Generate a new assignment statement.
        Returns the name of the assigned variable
        and the string representation of the whole assignment as a dictionary
        """
        varName = new_var_name(local_random=self.local_random, state=state['variables'], dont_use=self.var_names)
        self.var_names.append(varName)
        return {
            "name": varName,
            "statement": self.gen_assignment_statement(variables=state['variables'], arrays=state["arrays"])
        }

    def gen_reassignment(self, state):
        """
        Generate a new reassignment statement.
        Returns the name of the assigned variable 
        and the string representation of the whole assignment as a dictionary.
        """
        # note: we have to be careful to not change the secrecy of the variable
        # that means if the variable is public, we can only use othe public variables

        # discard readonly variables (such as loop counters)
        writable_variables = [v for v,info in state["variables"].items() if "isReadonly" not in info or info["isReadonly"] != True]
        # if a reassignment is not possible, generate a fresh one
        if(len(writable_variables) == 0):
            return self.gen_fresh_assignment(state)
        to_be_reassigned = self.local_random.choice(writable_variables)
        variables_to_use = state["variables"]
        arrays_to_use = state["arrays"]

        # check if public. If yes, only use public variables in the reassignment
        if not state["variables"][to_be_reassigned]["isSecret"]:
            variables_to_use = {var: val for var, val in state["variables"].items() if not val['isSecret']}
            arrays_to_use = {arr: val for arr, val in state["arrays"].items() if not val['isSecret']}

        # choose if the reassignment should contain the original variable
        use_original_var = to_be_reassigned if self.local_random.random() < config.get("REASSIGNMENT_TARGET") else None
        # if the target variable is an input, use it in the expression in any case
        if "isInput" in state['variables'][to_be_reassigned]:
            use_original_var = to_be_reassigned
        return {
            "name": to_be_reassigned,
            "statement": self.gen_assignment_statement(variables=variables_to_use, arrays=arrays_to_use, useVar=use_original_var)
        }

    def gen_assignment_statement(self, variables, arrays, useVar = None, depth = None):
        """
        Generate a new assignment statement.
        If useVar is specified, the respective variable will appear in the expression in any case
        """
        if depth == None:
            # get probabilities for different depths from config
            depth_probs = config.get("ARITHMETIC_EXPRESSION_DEPTH_PROB")
            population = [int(k) for k in depth_probs.keys()]
            weights = [int(v) for k,v in depth_probs.items()]
            depth = self.local_random.choices(population=population, weights=weights, k=1)[0]

        try:
            return gen_arithmetic_expression(local_random=self.local_random, min_val=config.get("MIN_INIT_INT_VAL"), max_val=config.get("MAX_INIT_INT_VAL"), bin_ops=config.get("OPS")["BIN_OPS"], depth=depth, variables=variables, arrays=arrays, useVar=useVar)
        except (ValueOutOfRangeError, GeneratedValueOutOfRangeError, ZeroDivisionError, ValueError, TypeError):
            return self.gen_assignment_statement(variables, arrays, useVar, depth)
    
    def generate_input(self, programState, party):
        """
        Generates an assignment that is marked as a secret input from the specified party.
        """
        var_name = new_var_name(local_random=self.local_random, state=programState, dont_use=self.var_names)
        self.var_names.append(var_name)
        value = gen_constant_int(self.local_random, config.get("MIN_INIT_INT_VAL"), config.get("MAX_INIT_INT_VAL"))
        ast_node = ast.parse(f"{var_name} = {value}").body[0]
        
        secret = self.local_random.random() < config.get("INPUT_SECRET_PROB", 1.0)
        programState["variables"][var_name] = {
            "value": int(value),
            "isSecret": secret,
            "isInput": True,
            "party": party
        }
        ast_node.isReadonly = True
        ast_node.state = programState
        return ast_node

    def generate_assignment(self, programState):
        if self.local_random.random() < config.get("USE_ARRAYS"):
            return self.generate_array_assignment(programState)
        else:
            return self.generate_int_assignment(programState)

    def generate_array_assignment(self, programState):
        # only condiser arrays that are not empty for reassignment
        non_empty_arrays = {arr: info for arr, info in programState['arrays'].items() if info["length"] > 0}
        if len(non_empty_arrays) == 0:
            return self.gen_fresh_array(programState)
        else:
            # check config for probabilities
            probs = config.get("ARRAY_GEN_PROB")
            # bias choice which type of array assignment to generate according to the config
            choices = [0, 1, 2]
            weights = [probs["NEW_ARRAY"], probs["REASSIGN_ELEMENT"], probs["REASSIGN_ALL_ELEMENTS"]]
            c = self.local_random.choices(population=choices, weights=weights, k=1)[0]
            if c == 0:
                return self.gen_fresh_array(programState)
            elif c == 1:
                # reassign a single element
                return self.gen_array_reassignment(programState, whole_array=False)
            else:
                # reassign all elements
                return self.gen_array_reassignment(programState, whole_array=True)

    # arr[x] = y or # arr[:] = [y] * len(arr)
    def gen_array_reassignment(self, programState, whole_array):
        state = copy.deepcopy(programState)
        non_empty_arrays = {arr: info for arr, info in state['arrays'].items() if info["length"] > 0}
        # if a reassignment is not possible, generate a fresh one
        if(len(non_empty_arrays) == 0):
            return self.gen_fresh_array(state)
        # choose a random array
        to_be_reassigned = self.local_random.choice(list(non_empty_arrays.keys()))
        array_length = state["arrays"][to_be_reassigned]["length"]
        
        # choose random index
        reassign_index = self.local_random.choice(range(array_length))
        # get an expression that is equivalent to the chosen index
        #   only use public arrays/variables if the array is not indexable using secrets
        is_oram = state["arrays"][to_be_reassigned]["secretIndices"]
        vars_for_index = state["variables"]
        arrays_for_index = state["arrays"]
        if not is_oram:
            vars_for_index = {var: val for var, val in state["variables"].items() if not val['isSecret']}
            arrays_for_index = {arr: val for arr, val in state["arrays"].items() if not val['isSecret']}
        rand_index_str = synthesize_arithmetic_expression(
            local_random=self.local_random,
            all_vars=vars_for_index,
            all_arrs=arrays_for_index,
            target=reassign_index
        )

        # generate expression for the new value
        variables_to_use = state["variables"]
        arrays_to_use = state["arrays"]

        # check if public. If yes, only use public variables/arrays in the reassignment
        if not state["arrays"][to_be_reassigned]["isSecret"]:
            variables_to_use = {var: val for var, val in state["variables"].items() if not val['isSecret']}
            arrays_to_use = {arr: val for arr, val in state["arrays"].items() if not val['isSecret']}

        # choose if the reassignment should contain the original array entry
        # (or, if we reassign all elements of the array, if it should contain one element from the array)   
        use_original_var = f"{to_be_reassigned}[{rand_index_str}]" if self.local_random.random() < config.get("REASSIGNMENT_TARGET") else None
        
        statement = self.gen_assignment_statement(variables=variables_to_use, arrays=arrays_to_use, useVar=use_original_var)

        if whole_array:
            code_line = f"{to_be_reassigned}[:] = [{statement}] * {array_length}"
        else:
            code_line = f"{to_be_reassigned}[{rand_index_str}] = {statement}"

        # construct node
        ast_node = ast.parse(code_line).body[0]

        # execute line to check for overflows and get values
        try:
            _, newArrays = execute_code(state['variables'], state["arrays"], ast_node)
        except (ValueOutOfRangeError, ZeroDivisionError, ValueError, AssertionError, TypeError):
            return self.generate_array_assignment(state)

        state["arrays"] = newArrays

        # append state
        ast_node.state = state
        return ast_node

    # arr = [x, y, z]
    def gen_fresh_array(self, programState):
        state = copy.deepcopy(programState)

        # name of the array
        varName = new_var_name(local_random=self.local_random, state=state['variables'], dont_use=self.var_names)
        self.var_names.append(varName)
        length = self.local_random.randint(config.get("ARRAY_MIN_LENGTH"), config.get("ARRAY_MAX_LENGTH"))

        # decide if this array includes secret integers or public ones
        isSecret = self.local_random.choice([True, False])

        # decide if this array can be indexed using secrets
        isOram = False
        if config.get("USE_ORAM"):
            isOram = self.local_random.random() < config.get("ORAM_PROB")
            # ORAM always has secret values
            isSecret = True
            # MP-SPDZ ORAM does not support ORAMs of size 1
            # also, would not make much sense either way
            if length == 1:
                length += 1

        arrays_to_use = state["arrays"]
        variables_to_use = state["variables"]

        if not isSecret:
            # only use public integers etc if the array should be public
            arrays_to_use = {arr: info for arr, info in arrays_to_use.items() if not info["isSecret"]}
            variables_to_use = {v: info for v, info in variables_to_use.items() if not info["isSecret"]}

        values_str = [
            self.gen_assignment_statement(variables=variables_to_use, arrays=arrays_to_use, depth=0)
            for _ in range(length)
        ]
        list_str = f"[{', '.join(values_str)}]"
        codeLine = f"{varName} = {list_str}"

        # construct node
        ast_node = ast.parse(codeLine).body[0]

        # execute line to check for overflows and get values
        try:
            _, newArrays = execute_code(state['variables'], state["arrays"], ast_node)
        except ValueOutOfRangeError:
            self.generate_array_assignment(state)
        
        state["arrays"][varName] = {
            "secretIndices": isOram,
            "isSecret": isSecret, # refers to the array elements
            "values": newArrays[varName]["values"],
            "length": length
        }

        # append state
        ast_node.state = state
        return ast_node


    def generate_int_assignment(self, programState):
        """
        Generates either a new assignment or a reassignment.
        Ensures that public variables do not get secret values assigned.
        Returns an AST node of the assignment, which has a `state` attribute containing the state *after* the assignment.
        """
        state = copy.deepcopy(programState)
        assignment = self.gen_assignment(state=state)

        # execute it in the current state to get the value
        codeLine = f"{assignment['name']} = {assignment['statement']}"

        # construct node
        ast_node = ast.parse(codeLine).body[0]

        # check secrecy of new assignment
        isSecret = SecrecyVisitor(state["variables"], state["arrays"]).check_secrecy(ast_node)

        newVars = {}
        # check if we are in the bounds of the allowed integer values
        try:
            newVars, newArrays = execute_code(state['variables'], state["arrays"], ast_node)
        except ValueOutOfRangeError:
            # if the assignment leads to an over/underflow, try again
            return self.generate_int_assignment(programState)
        except (ZeroDivisionError, ValueError, AssertionError, TypeError):
            # try again
            return self.generate_int_assignment(programState)

        # update secrecy value of variable
        newVars[assignment['name']]["isSecret"] = isSecret
        # update the state with the new variables and arrays
        state['variables'] = newVars
        state['arrays'] = newArrays

        # append state
        ast_node.state = state
        return ast_node

    def generate_branch(self, programState, lines, current_depth):
        """
        Generates an if-then-else block.
        It is randomly chosen if there is an else block.
        Returns an AST node of the block, which also includes the state for each "line".
        Furthermore, the AST.If node contains a `willExecute` attribute.
        """
        original_state = copy.deepcopy(programState)
        state = programState.copy()

        # save the current state before branching.
        # when we close the branch, we discard local variables that were defined in the branch
        variableStatesBeforeBranching = state['variables'].copy()
        arrayStatesBeforeBranching = state['arrays'].copy()
        
        # generate if statement and body
        # don't use secrets as guards if specified globally
        variablesForGuard = variableStatesBeforeBranching
        arraysForGuard = arrayStatesBeforeBranching
        if not(config.get("ALLOW_SECRET_GUARDS")):
            variablesForGuard = {var: val for var, val in variableStatesBeforeBranching.items() if not val['isSecret']}
            arraysForGuard = {arr: info for arr, info in arrayStatesBeforeBranching.items() if not info['isSecret']}

        branchGuard = gen_guard(self.local_random, config.get("MIN_INT_VAL"), config.get("MAX_INT_VAL"), config.get("OPS")["COMP_OPS"], config.get("OPS")["BIN_BOOL_OPS"], variablesForGuard, arraysForGuard)
        willBranchExecute = True
        
        try:
            willBranchExecute = evaluate_statement(variableStatesBeforeBranching, arrayStatesBeforeBranching, branchGuard)
        except ValueOutOfRangeError:
            # retry
            return self.generate_branch(original_state, lines, current_depth)

        # decide if we want an else block (needs more lines)
        # if the then branch will not execute, make it more likely to generate an else
        else_prob = 0.5 if willBranchExecute else 0.85
        generateElse = self.local_random.random() < else_prob and lines > 4

        # decide how many lines are used for the if and for the else
        linesForBranch = lines
        linesForElse = 0
        if generateElse:
            linesForElse = self.local_random.randint(1, linesForBranch - 1)
            linesForBranch -= linesForElse

        if_body, state_after_if = self.generate_body(state, linesForBranch, current_depth + 1)

        else_body = []
        state_after_else = {}
        if generateElse:
            state_for_else = state.copy()
            state_for_else["variables"] = variableStatesBeforeBranching.copy()
            state_for_else["arrays"] = arrayStatesBeforeBranching.copy()
            else_body, state_after_else = self.generate_body(state, linesForElse, current_depth + 1)
        
        # after the branch is closed, the new state discards all variables that were locally defined in the branch
        newVariableStates = variableStatesBeforeBranching
        newArrayStates = arrayStatesBeforeBranching
        if willBranchExecute:
            newVariableStates = mergeState(variableStatesBeforeBranching, state_after_if["variables"])
            newArrayStates = mergeState(arrayStatesBeforeBranching, state_after_if["arrays"])
        elif generateElse:
            newVariableStates = mergeState(variableStatesBeforeBranching, state_after_else["variables"])
            newArrayStates = mergeState(arrayStatesBeforeBranching, state_after_else["arrays"])
        state["variables"] = newVariableStates
        state["arrays"] = newArrayStates

        # construct ast node
        # only parses if the branch has a body
        statement = f"if ({branchGuard}):\n\tdummy_variable = 0"
        # ast.parse creates a module. We only want the if node
        node = ast.parse(statement).body[0]
        node.body = if_body
        node.orelse = else_body
        # the state *after* the branch has been executed has either the variable states after the branch or after the else
        node.state = copy.deepcopy(state)
        node.willExecute = willBranchExecute

        return (node, state)

    def generate_loop(self, programState, lines, current_depth):
        """
        Generates a loop of the form `for <variable> in range(<constant/variable>)`.
        Returns an AST node of the block, which also includes the state for each "line".
        Furthermore, the AST.For node contains a `willExecute` attribute (which is False if the loop is e.g. of the form `for i in range(-1)`).
        """
        original_state = copy.deepcopy(programState)
        state = copy.deepcopy(programState)

        variablesBeforeLoop = state['variables'].copy()
        arraysBeforeLoop = state['arrays'].copy()

        # here we set depth to 0, which means we will either have a variable or a single constant as loop guard.
        # min val is -1 because we don't want to generate 50% loops that never execute.
        try:
            vars_for_iters = variablesBeforeLoop
            arrays_for_iters = arraysBeforeLoop
            min_val = -1
            # silph only allows constants for this
            if "silph" in config.get("SUPPORTED_DSL"):
                vars_for_iters = {}
                arrays_for_iters = {}
            # when translating to fixed point programs, we have to cast the loop guard to int.
            # This does not really work with negative numbers, so we set the min-value to 0
            if "mpspdz-field-fixed" in config.get("SUPPORTED_DSL"):
                min_val = 0
            
            # if we don't allow secret guards, we also don't allow secret loop iterations
            if not config.get("ALLOW_SECRET_GUARDS"):
                vars_for_iters = {v: info for v,info in vars_for_iters.items() if not info["isSecret"]}
                arrays_for_iters = {v: info for v,info in arrays_for_iters.items() if not info["isSecret"]}
            
            iterations = gen_arithmetic_expression(local_random=self.local_random, min_val=min_val, max_val=config.get("MAX_LOOP_ITERATIONS"), bin_ops=config.get("OPS")["BIN_OPS"], depth=0, variables=vars_for_iters, arrays=arrays_for_iters)
        except (ValueOutOfRangeError, GeneratedValueOutOfRangeError, ZeroDivisionError, ValueError, TypeError):
            return self.generate_loop(original_state, lines, current_depth)
        # loop counter is initialized to 0
        loopCounter = new_var_name(local_random=self.local_random, state=state['variables'], dont_use=self.var_names)
        self.var_names.append(loopCounter)
        # loop counter is readonly to avoid infinite loops
        state['variables'][loopCounter] = { "value": 0, "isSecret": False, "isReadonly": True }

        loop_body, _ = self.generate_body(state, lines, current_depth + 1)

        # construct ast node
        # only parses if the branch has a body
        statement = f"for {loopCounter} in range({iterations}):\n\tdummy_variable = 0"
        # ast.parse creates a module. We only want the if node
        module_node = ast.parse(statement)
        module_node.body[0].body = loop_body
        module_node.body[0].orelse = []
        
        variablesAfterLoop = {}
        arraysAfterLoop = {}
        try:
            variablesAfterLoop, arraysAfterLoop = execute_code(variablesBeforeLoop, arraysBeforeLoop, module_node)
        except (ValueOutOfRangeError, IndexError, ZeroDivisionError, ValueError, AssertionError, TypeError):
            # note: We choose array indices randomly and also use variables for that. Since these variables
            #   can change over loop iterations, the indices might become invalid, resulting in an IndexError.
            # retry generating a loop to avoid over/underflows.
            # If this happens too often, this will eventually trigger an RecursionError
            return self.generate_loop(original_state, lines, current_depth)

        node = module_node.body[0] 
        # discard local variables defined in the loop
        state['variables'] = mergeState(variablesBeforeLoop, variablesAfterLoop)
        state["arrays"] = mergeState(arraysBeforeLoop, arraysAfterLoop)
        # set state (state after loop has been executed)
        node.state = copy.deepcopy(state)
        # components of the node are readonly because it does not really make sense to mutate them.
        # e.g. instead of mutating `for i in range(x)` to `for i in range((x + 0))` we could just as well mutate x directly.
        # the loop node itself is not Readonly though.
        node.iter.isReadonly = True
        node.target.isReadonly = True

        node.willExecute = True
        try:
            if evaluate_statement(original_state["variables"], original_state["arrays"], iterations) < 1:
                node.willExecute = False
        except ValueOutOfRangeError:
            # retry.
            # If this happens too often, this will eventually trigger an RecursionError
            return self.generate_loop(original_state, lines, current_depth)

        return (node, state)

    def generate_checksum(self, state):
        """
        Generates return statement of the form `return [<var1>, <var2>, ...]`.
        Also includes array elements
        Attribute `isReadonly` of the resulting node is set to True.
        """
        values = list(state['variables'].keys())
        for arr, arr_info in state["arrays"].items():
            for i in range(arr_info["length"]):
                values.append(f"{arr}[{i}]")

        checksum_code = f"return [{', '.join(values)}]"
        checksum_node = ast.parse(checksum_code).body[0]
        new_state = state.copy()

        # MRs should not modify checksum
        checksum_node.isReadonly = True
        checksum_node.state = new_state
        return checksum_node

    def main(self, lines: int = 50):
        """
        Generates a main function with random python code.
        Generates exactly `lines` lines of Code.
        Returns an AST of the generated code with additional attributes:
            - `state`: state of the program *after* this line has executed.
            - `isReadonly`: indicates that this line should not be modified by MRs.
            - `willExecute`: nodes for If and For statements have this attribute, which can be used to find dead code regions.
        """

        state = {
            "variables": {},
            "arrays": {},
            "isReadonly": False,
        }
        
        module = ast.parse(f"def {config.get('MPC_MAIN_FUNCTION_NAME')}():\n\tdummy_variable = 42")
        module.body[0].body = []
        module.body[0].state = copy.deepcopy(state)

        # create a few secret inputs for parties
        for party in range(config.get("PARTIES_NUM")):
            input_num = self.local_random.randint(config.get("MIN_INPUTS_PER_PARTY"), config.get("MAX_INPUTS_PER_PARTY"))
            for _ in range(input_num):
                node = self.generate_input(state, party)
                module.body[0].body.append(node)
                state = copy.deepcopy(node.state)

        # subtract input assignments, main funciton definition and checksum at the end
        lines_left = lines - len(module.body[0].body) - 2

        new_body, final_state = self.generate_body(current_state=state, max_lines=lines_left, current_depth=0)
        module.body[0].body += new_body
        
        checksum = self.generate_checksum(final_state)
        module.body[0].body.append(checksum)

        # state of module is empty
        module.state = {
            "variables": {},
            "arrays": {},
            "isReadonly": False,
        }
        return (module, final_state)

    def generate_body(self, current_state = None, max_lines: int = 20, current_depth = 0):
        """
        Generates the body of a function/if block/for loop.
        Returns a list of AST nodes as well as the final state of the program as a tuple.
        """
        
        prob_branch = config.get("PROB_BRANCH")
        prob_loop = prob_branch + config.get("PROB_LOOP")
        current_lines = 0
        body = []

        state = {
            "variables": {},
            "arrays": {},
        }
        if current_state != None:
            state = copy.deepcopy(current_state)

        body_lines = max_lines - 1

        while current_lines < body_lines:
            rand = self.local_random.random()
            node = None
            new_state = None

            lines_left = body_lines - current_lines

            if is_block_possible(current_depth, config.get("MAX_DEPTH"), current_lines, body_lines) and rand < prob_branch:
                lines_for_if_block = decide_block_size(self.local_random, lines_left, config.get("MAX_BLOCK_LINES"))
                node, new_state = self.generate_branch(state, lines_for_if_block, current_depth)
                current_lines += lines_for_if_block + 1
                if len(node.orelse) != 0: current_lines += 1
            elif is_block_possible(current_depth, config.get("MAX_DEPTH"), current_lines, body_lines) and rand < prob_loop:
                lines_for_loop = decide_block_size(self.local_random, lines_left, config.get("MAX_BLOCK_LINES"))
                node, new_state = self.generate_loop(state, lines_for_loop, current_depth)
                current_lines += lines_for_loop + 1
            else:
                node = self.generate_assignment(state)
                new_state = node.state
                current_lines += 1

            # update state
            state = copy.deepcopy(new_state)

            # assign some random number to the node.
            # this is because we want other parts of the framework (e.g. translation) to be deterministic.
            # since there are still situations where we want to choose from some options in e.g. translation,
            #   it's easiest to just store a seed in the IR.
            node.rand = self.local_random.randint(0,config.get("RANDOM_RANGE"))

            body.append(node)

        # last line is always an assignment (to avoid e.g. empty if blocks)
        node = self.generate_assignment(state)
        body.append(node)
        
        # return the code and the last state
        return (body, node.state)
