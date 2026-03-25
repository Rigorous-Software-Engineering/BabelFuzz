import operator
from src.main_pipeline.intermediate_representation import ir_ast
from src.global_utils import config
import copy

def choose_negative_or_zero_field(arrays, min_val, max_val, local_random):
    # filter arrays that have at least one negative value
    negative_arrays = {
        name: info for name,info in arrays.items()
        # note: we also discard None values because of the vectorization MR
        #       (we sometimes can't know if a value is 0 or has the replaced variable value, which is why we set the array value to None in these cases.)
        if any(value != None and value <= max_val and value >= min_val for value in info["values"])
    }
    
    if not negative_arrays:
        return None
    
    arr_name = local_random.choice(list(negative_arrays.keys()))
    values = negative_arrays[arr_name]["values"]
    
    # Find all indices with negative values (where the value is not None)
    negative_indices = [idx for idx,value in enumerate(values) if value != None and value <= max_val and value >= min_val]
    
    # Choose a random negative index
    idx = local_random.choice(negative_indices)
    
    return ir_ast.Subscript(
        value=ir_ast.Name(id=arr_name, ctx= ir_ast.Load()),
        slice=ir_ast.Constant(idx),
        ctx=ir_ast.Load()
    )

def generate_negative_iteration_node(state, context_node, local_random, use_variables = True):
    """
    Returns either a new Constant AST node with a negative value or 0.
    or a Name node describing a variable with a negative value or 0.
    It uses the context_node to check where in the program the loop is placed and if it is safe to use certain variables.
    """
    # there are a few options:
    #   - Constant with a non-positive value
    #   - Variable that already has a non-positive value (careful: value could change inside a loop)
    #   - array field that already has a non-positive value (careful: value could change inside a loop)

    min_val = min(0, config.get("MIN_INT_VAL"))
    max_val = 0

    # MP-SPDZ fixed point has a problem with negative loop iterations
    if "mpspdz-field-fixed" in config.get("SUPPORTED_DSL"):
        min_val = 0

    # construct constant Node
    res_const = ir_ast.Constant(local_random.randint(min_val, max_val))

    # if we don't want to use variables, use a constant
    if not use_variables:
        return res_const

    # get all variables that are currently negative or zero
    negative_vars = [variable for variable, info in state["variables"].items() if info["value"] <= max_val and info["value"] >= min_val]
    # if there are none, return the constant
    if len(negative_vars) == 0:
        return res_const

    # if we are in a loop and want to use a variable, we have to be sure that the value of the variable will never change.
    # we can use a negative helper variable for that.
    res_helper = None
    if ir_ast.get_parent_loop(context_node) != None:
        # if we have the negative helper input or zero
        if "mrnegativeone" in negative_vars:
            res_helper = ir_ast.Name(id="mrnegativeone", ctx=ir_ast.Load())
        elif "mrzero" in negative_vars:
            res_helper = ir_ast.Name(id="mrzero", ctx=ir_ast.Load())

    # this means no loop encloses this node, so all negative variables/array elements are safe to use.
    res_var = None
    res_arr = None
    if ir_ast.get_parent_loop(context_node) == None:
        variable = local_random.choice(negative_vars)
        res_var = ir_ast.Name(id=variable, ctx=ir_ast.Load())
        res_arr = choose_negative_or_zero_field(state["arrays"], min_val, max_val, local_random)
    
    # choose a random option
    options = [op for op in [res_const, res_helper, res_var, res_arr] if op != None]
    return local_random.choice(options)

# synthesize a number by choosing a random variable and returning a node calculating
# `<number> + <var> - <var>`
def synthesize_number_simple(local_random, number, availableVars, available_arrays, onlyPublicVariables):
    variables = availableVars
    # we are not interested in empty arrays
    arrays = {k: v for k, v in available_arrays.items() if v['length'] > 0}
    if onlyPublicVariables:
        # only keep variables/arrays that are not marked as secret
        # otherwise, the MPC compiler might mark the result as secret, since secrets are involved in the computation
        variables = {k: v for k, v in variables.items() if not v['isSecret']}
        arrays = {k: v for k, v in arrays.items() if not v['isSecret']}

    # if e.g. all variables and arrays are secret but we want a public number, return a constant
    if len(variables) == 0 and len(arrays) == 0:
        return ir_ast.Constant(number)
    
    # randomly pick a variable or array element
    num_node = None

    # if we have variables and either have no arrays or choose it randomly, use a random variable 
    if len(variables) > 0 and (len(arrays) == 0 or local_random.random() < 0.5):
        var_name = local_random.choice(list(variables.keys()))
        num_node = ir_ast.Name(id=var_name, ctx=ir_ast.Load())
    else:
        # otherwise, choose a random element from a random array
        arr_name = local_random.choice(list(arrays.keys()))
        length = arrays[arr_name]["length"]
        idx = local_random.choice(range(0,length))
        sl = ir_ast.Constant(idx)
        num_node = ir_ast.Subscript(value=ir_ast.Name(id=arr_name, ctx= ir_ast.Load()), slice=sl, ctx=ir_ast.Load())
        sl.parent = num_node

    # `x - x` is always 0
    zero_node = ir_ast.BinOp(
        left=copy.deepcopy(num_node),
        op=ir_ast.Sub(),
        right=copy.deepcopy(num_node)
    )

    # if zero is the number we want to synthesize
    if number == 0:
        return zero_node
    
    # else, add the desired number to zero and return that (randomly on the left or right)
    l, r = (zero_node, ir_ast.Constant(number)) if local_random.choice([0, 1]) == 0 else (ir_ast.Constant(number), zero_node)
    return ir_ast.BinOp(
        left=l,
        op=ir_ast.Add(),
        right=r
    )

def generate_false_test(state, min_depth, max_depth, local_random, use_helper_vars = True, use_state_vars = False, use_secrets = True):
    variables = {}

    # use variables and array elements from the state
    # attention: if this test will be used inside a loop, there is no guarantee that it will evaluate to false on every iteration!
    if use_state_vars:
        for name, info in state["variables"].items():
            if not use_secrets and info["isSecret"]:
                continue
            variables[name] = {"value": info["value"]}
        for name, info in state["arrays"].items():
            if not use_secrets and info["isSecret"]:
                continue
            for idx in range(info["length"]):
                if info["values"][idx] != None:
                    variables[f"{name}[{idx}]"] = {"value": info["values"][idx]}

    # use the inserted inputs (that are already available), since we know that their value will never change
    for name, val in config.get("HELPER_INPUTS").items():
        if name in state["variables"]:
            if use_secrets and use_helper_vars:
                variables[name] = {"value": val}
            else:
                # make sure the helper vars were not added before
                if name in variables:
                    del variables[name]


    # choose the depth of the guard expression
    depth = local_random.randint(min_depth, max_depth)
    return synthesize_bool_expression(variables, False, depth, local_random)

def synthesize_bool_expression(variables, expected_value, depth, local_random):
    """
    Returns an AST representation of a random boolean expression over <variables> and random constants.
    Evaluates to <expected_value> and has the specified <depth>.
    """
    syn = Synthesizer(local_random)
    res = syn.SynPred(variables, expected_value, depth)
    return ir_ast.parse(res).body[0].value

# Adapted from Sun et al. "Finding Compiler Bugs via Live Code Mutation". DOI: 10.1145/2983990.2984038
class Synthesizer:
    """Synthesizes random predicates over a given environment."""

    local_random = None
    
    def __init__(self, local_random):
        self.local_random = local_random

    def SynPred(self, env, expected, depth):
        if depth == 0:
            return self.SynAtom(env, expected)
        
        operators = []

        allowed_ops = config.get_nested(["OPS", "BIN_BOOL_OPS"])
        if "and" in allowed_ops: operators.append(self.SynCon)
        if "or" in allowed_ops: operators.append(self.SynDis)
        # we cant use negation with Silph
        if "silph" not in config.get("SUPPORTED_DSL"): operators.append(self.SynNeg)

        func = self.local_random.choice(operators)
        return func(env, expected, depth)
    
    def SynNeg(self, env, expected, depth):
        return self.Expr("not", self.SynPred(env, not expected, depth - 1))
    
    def SynCon(self, env, expected, depth):
        if expected:
            left_expected = True
            right_expected = True
        else:
            options = [
                (True, False),
                (False, True),
                (False, False)
            ]
            left_expected, right_expected = self.local_random.choice(options)
        
        left_pred = self.SynPred(env, left_expected, depth - 1)
        right_pred = self.SynPred(env, right_expected, depth - 1)
        return self.Expr("and", left_pred, right_pred)
    
    def SynDis(self, env, expected, depth):
        if not expected:
            left_expected = False
            right_expected = False
        else:
            options = [
                (True, True),
                (True, False),
                (False, True)
            ]
            left_expected, right_expected = self.local_random.choice(options)
        
        left_pred = self.SynPred(env, left_expected, depth - 1)
        right_pred = self.SynPred(env, right_expected, depth - 1)
        return self.Expr("or", left_pred, right_pred)

    def SynAtom(self, env, expected):
        variable_names = list(env.keys())
        # if there are no variables, return fallbacks
        if not variable_names:
            if expected:
                return "(1 == 1)"
            else:
                return "(1 == 0)"
        
        # map ops to functions
        ops = {
            "==": operator.eq,
            "!=": operator.ne,
            ">": operator.gt,
            "<": operator.lt,
            ">=": operator.ge,
            "<=": operator.le
        }

        # remove ops that are not in config
        config_ops = config.get_nested(["OPS", "COMP_OPS"])
        ops = {op: fun for op,fun in ops.items() if op in config_ops}

        # either use one or two variables
        if self.local_random.random() < 0.5:
            # Use a variable and a constant
            v = self.local_random.choice(variable_names)
            v_value = env[v]["value"]
            constant = self.local_random.randint(config.get("MIN_INT_VAL"), config.get("MAX_INT_VAL"))
            
            # Find operators that make the expression evaluate to <expected>
            valid_operators = [op for op, func in ops.items() if func(v_value, constant) == expected]
            if len(valid_operators) == 0:
                # If no operators satisfy the condition, return the expected value
                return str(expected)
            operator_symbol = self.local_random.choice(valid_operators)
            return f"{v} {operator_symbol} {constant}"
        else:
            # Use two variables
            if len(variable_names) >= 2:
                v1, v2 = self.local_random.sample(variable_names, 2)
            else:
                v1 = variable_names[0]
                v2 = variable_names[0]
            v1_value = env[v1]["value"]
            v2_value = env[v2]["value"]
            
            # Find operators that make the expression evaluate to <expected>
            valid_operators = [op for op, func in ops.items() if func(v1_value, v2_value) == expected]
            if not valid_operators:
                # If no operators satisfy the condition, return True or False
                return str(expected)
            operator_symbol = self.local_random.choice(valid_operators)
            return f"{v1} {operator_symbol} {v2}"

    def Expr(self, op, left, right=None):
        # if this is an unary expression
        if right is None:
            return f"{op} ({left})"
        return f"({left}) {op} ({right})"

def extract_secret_non_helper(vars_and_arrays):
    secret_vars = {}
    secret_arrays = {}
    for name, info in vars_and_arrays["variables"].items():
        if info["isSecret"] and not name in config.get("HELPER_INPUTS"):
            secret_vars[name] = info
    for name, info in vars_and_arrays["arrays"].items():
        if info["isSecret"] and not name in config.get("HELPER_ARRAYS").keys():
            secret_arrays[name] = info
    return (secret_vars, secret_arrays)
