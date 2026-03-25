import ast
import operator
import copy
from src.global_utils import config
from src.global_utils.global_utils import random_string
from src.main_pipeline.intermediate_representation import evaluate_statement

# used in gen_arithmetic_expression()
class GeneratedValueOutOfRangeError(Exception):
    pass

# filters the variable/array state dict to only include public ones
def get_public_vars(variables):
    return {v: info for v,info in variables.items() if not info["isSecret"]}

# generate a random expression with a given depth
def gen_arithmetic_expression(local_random, min_val, max_val, bin_ops, depth=0, variables = None, arrays = None, useVar = None):
    if variables == None: variables = {}
    if arrays == None: arrays = {}
    if depth == 0:
        # if we specify that `useVar` has to be used and the expression has depth 0, we just return this variable
        if useVar != None:
            res_expr = useVar
             # check if expression is within bounds
            val = evaluate_statement(variables, arrays, res_expr)
            # tricky situation: we have to use this variable but it is out of bounds (e.g. when the operation is a shift).
            # in this case we throw an error that is caught a few lines below so we pick a different operation with less strict value requirements
            if val > max_val or val < min_val:
                raise GeneratedValueOutOfRangeError
            return res_expr
        else:
            res_expr = choose_variable_or_array_element(local_random, min_val, max_val, variables, arrays)
    else:
        # randomly use the `useVar` variable left or right
        useVar_left = None
        useVar_right = None
        if useVar != None:
            if local_random.random() < 0.5: useVar_left = useVar
            else: useVar_right = useVar
        
        # weighted choice
        ops = [o for o, _w in bin_ops.items()]
        ops_weights = [w for _o, w in bin_ops.items()]
        op = local_random.choices(ops, ops_weights)[0]

        try:            
            # there are some limitations on the right operand for shifts and for the pow operator
            vars_for_res1 = variables
            arrays_for_res1 = arrays
            vars_for_res2 = variables
            arrays_for_res2 = arrays
            max_val_for_res2 = max_val
            use_var_res1 = useVar_left
            use_var_res2 = useVar_right
            
            # shifting by the bitlength or more is undefined in e.g. C/EMP
            if op == ">>" or op == "<<":
                max_val_for_res2 = config.get("BIT_LENGTH") - 1
                # silph does not allow variables as right operand for shifts
                if "silph" in config.get("SUPPORTED_DSL"):
                    vars_for_res2 = {}
                    arrays_for_res2 = {}
                    # use the variable on the left in this case, since silph does not allow vars on the right side for shifts
                    if use_var_res2 != None:
                        use_var_res2 = None
                        use_var_res1 = useVar_right

                # ezpc only allows public values on the right side of shifts
                if "ezpc" in config.get("SUPPORTED_DSL"):
                    vars_for_res2 = get_public_vars(vars_for_res2)
                    arrays_for_res2 = get_public_vars(arrays_for_res2)
                    # like before, use the variable on the left in this case
                    if use_var_res2 != None:
                        use_var_res2 = None
                        use_var_res1 = useVar_right

            # for the pow operator in ezpc, all involved expressions have to be public
            if op == "**" and "ezpc" in config.get("SUPPORTED_DSL"):
                vars_for_res1 = get_public_vars(vars_for_res1)
                arrays_for_res1 = get_public_vars(arrays_for_res1)
                vars_for_res2 = get_public_vars(vars_for_res2)
                arrays_for_res2 = get_public_vars(arrays_for_res2)
                use_var_res1 = None
                use_var_res2 = None

            res1 = gen_arithmetic_expression(local_random, min_val, max_val, bin_ops, depth-1, vars_for_res1, arrays_for_res1, use_var_res1)
            res2 = gen_arithmetic_expression(local_random, min_val, max_val_for_res2, bin_ops, depth-1, vars_for_res2, arrays_for_res2, use_var_res2)
        except GeneratedValueOutOfRangeError:
            # this means that we wanted to use a value which is out of bounds.
            # Happens if we e.g. want to use a shift which has stricter requirements regarding the value of the right operand.
            # is this case, we just try again
            return gen_arithmetic_expression(local_random, min_val, max_val, bin_ops, depth, variables, arrays)

        # if this test run is for EMP or Silph, we use `int(x/y)` instead of `x // y` since the semantics of integer division in C/EMP do not match pythons floor division.
        if op == "//" and ("emp" in config.get("SUPPORTED_DSL") or "silph" in config.get("SUPPORTED_DSL") or "ezpc" in config.get("SUPPORTED_DSL")):
            return 'int(' + str(res1) + "/" + str(res2) + ')'

        res_expr = '(' + str(res1) + op + str(res2) + ')'

    # check if expression is within bounds
    val = evaluate_statement(variables, arrays, res_expr)
    if val > max_val or val < min_val:
        # try again
        return gen_arithmetic_expression(local_random, min_val, max_val, bin_ops, depth, variables, arrays)

    return res_expr

# synthesize an expression with a target value
def synthesize_arithmetic_expression(local_random, all_vars, all_arrs, target, max_depth=2, use_constants=True):
    
    variables = copy.deepcopy(all_vars)
    for v,info in variables.items():
        variables[v] = info["value"]
    arrays = copy.deepcopy(all_arrs)
    for arr,info in arrays.items():
        arrays[arr] = info["values"]

    # array indices are most often pretty small numbers in our case
    min_const = max(-10, config.get("MIN_INT_VAL"))
    max_const = min(10, config.get("MAX_INT_VAL"))
    constants = local_random.sample(list(range(min_const, max_const)), 10)
    
    ops = {
        '+': operator.add,
        '-': operator.sub,
        '*': operator.mul,
        # '<<': operator.lshift,
        # '>>': operator.rshift
    }
    
    var_names = list(variables.keys())
    
    array_elements = []
    for arr_name in arrays:
        for idx, val in enumerate(arrays[arr_name]):
            elem_name = f"{arr_name}[{idx}]"
            array_elements.append(elem_name)
    
    # combine variables, array elements, and constants
    operands = var_names + array_elements
    if use_constants:
        operands += [str(c) for c in constants]
    
    # lookup table for string representations of array elements etc
    value_lookup = dict(variables)
    if use_constants:
        value_lookup.update({str(c): c for c in constants})
    for arr_name in arrays:
        for idx, val in enumerate(arrays[arr_name]):
            elem_name = f"{arr_name}[{idx}]"
            value_lookup[elem_name] = val
    
    def helper(current, expr, depth):
        if depth > max_depth:
            return None
        # merge the two dicts and check if the expression is equal to the target
        if eval(expr, {**variables, **arrays}) == target:
            return expr
        op_list = list(ops.items())
        for op_symbol, op in local_random.sample(op_list, len(op_list)):
            for operand in local_random.sample(operands, len(operands)):
                try:
                    operand_value = value_lookup[operand]
                    new_value = op(current, operand_value)
                    new_expr = None
                    if local_random.random() < 0.5:
                        new_expr = f"({expr} {op_symbol} {operand})"
                    else:
                        new_expr = f"({operand} {op_symbol} {expr})"
                    result = helper(new_value, new_expr, depth+1)
                    if result:
                        return result
                except ValueError:
                    continue
        return None

    all_start_operands = var_names + array_elements
    if use_constants:
        all_start_operands += [str(c) for c in constants]
    for operand in local_random.sample(all_start_operands, len(all_start_operands)):
        expr = operand
        current_value = value_lookup[operand]
        result = helper(current_value, expr, 1)
        if result:
            return result
    
    # if nothing was found, just return the target number as a constant
    if use_constants:
        return str(target)

    # if we don't want to use constants, raise an Error
    raise Exception("Can't synthesize Expression")

# generate a new boolean expression with a given depth
# uses variables from the given state dict
# returns the string representation of the expression
def gen_boolean_expression(local_random, min_val, max_val, comp_ops, bin_bool_ops, depth=2, variables = None, arrays = None):
    if variables == None:
        variables = {}
    if arrays == None:
        arrays = {}
    # depth 0: variable or constant
    if depth == 0:
        return choose_variable_or_array_element(local_random, min_val, max_val, variables, arrays)
    # depth 1: comparison
    elif depth == 1:
        le = gen_boolean_expression(local_random, min_val, max_val, comp_ops, bin_bool_ops, depth-1, variables=variables, arrays=arrays)
        op = local_random.choice(comp_ops)
        re = gen_boolean_expression(local_random, min_val, max_val, comp_ops, bin_bool_ops, depth-1, variables=variables, arrays=arrays)
        return f'({le} {op} {re})'
    # depth 2: boolean expression
    else:
        le = gen_boolean_expression(local_random, min_val, max_val, comp_ops, bin_bool_ops, depth-1, variables=variables, arrays=arrays)
        op = local_random.choice(bin_bool_ops)
        re = gen_boolean_expression(local_random, min_val, max_val, comp_ops, bin_bool_ops, depth-1, variables=variables, arrays=arrays)
        return f'({le} {op} {re})'

# choose a variable, array element or constant that is within the given range
def choose_variable_or_array_element(local_random, min_val, max_val, variables, arrays):
    non_empty_arrays_with_valid_elements = {arr: info for arr, info in arrays.items() if info["length"] > 0 and any(min_val <= elem <= max_val for elem in info["values"])}
    variables_in_range = {key: info for key, info in variables.items() if min_val <= info["value"] <= max_val}
    if len(non_empty_arrays_with_valid_elements) > 0 and local_random.random() < 0.33:
        return choose_array_element(local_random, variables, non_empty_arrays_with_valid_elements, min_val, max_val)
    elif len(variables_in_range) > 0 and local_random.random() < 0.66:
        return local_random.choice(list(variables_in_range.keys()))
    else:
        return gen_constant_int(local_random, min_val, max_val)

# chooses an element of a random array where the element is between min_val and max_val
def choose_array_element(local_random, variables, arrays, min_val, max_val):
    # choose array
    arr_name = local_random.choice(list(arrays.keys()))

    # check if we can use secret variables/arrays for indexing this array
    is_oram = arrays[arr_name]["secretIndices"]
    vars_for_index = variables
    arrays_for_index = arrays
    if not is_oram:
        vars_for_index = {var: val for var, val in variables.items() if not val['isSecret']}
        arrays_for_index = {arr: val for arr, val in arrays.items() if not val['isSecret']}

    # choose random index from the array where the element is within range
    valid_indices = [i for i in range(arrays[arr_name]["length"]) if min_val <= arrays[arr_name]["values"][i] <= max_val]
    if len(valid_indices) == 0:
        return choose_array_element(local_random, variables, arrays, min_val, max_val)
    index = local_random.choice(valid_indices)
    # depth of the expression to be synthesized
    depth = local_random.randint(0,2)
    idx_str = synthesize_arithmetic_expression(local_random, vars_for_index, arrays_for_index, index, max_depth=depth)
    return f"{arr_name}[{idx_str}]"


def gen_constant_int(local_random, min, max):
    return str(local_random.randint(min, max))

# generate a new variable name that is not already in the variables dictionary
def new_var_name(local_random, length=5, state = None, dont_use = None):
    if state == None: state = {}
    if dont_use == None: dont_use = []
    return random_string(local_random, length, dont_use + list(state.keys()))

def gen_guard(local_random, min_val, max_val, comp_ops, bin_bool_ops, variables = {}, arrays = {}):
    depth = local_random.randint(1,2)
    return gen_boolean_expression(local_random, min_val, max_val, comp_ops, bin_bool_ops, depth=depth, variables=variables, arrays=arrays)

def mergeState(originalState, newState):
    res = {}
    for var in newState:
        if var in originalState:
            res[var] = newState[var]
    return res

# used to decide how large a block (if, else etc) should be.
# should be between 1 line and a third of the lines we have left to generate, but not more than the global maximum
def decide_block_size(local_random, linesLeft, max_lines):
    return local_random.randint(1, min(max(linesLeft // 3, 1), max_lines))

# check if we haven't reached the depth limit and have enough lines left for a block given the current state
def is_block_possible(current_depth, max_depth, current_lines, max_lines):
    return current_depth < max_depth and (current_lines + 2) < max_lines

class SecrecyVisitor(ast.NodeVisitor):
    """
    Used to check if an expression is secret.
    Visits all involved variables and checks secrecy value.
    If one is secret, the whole expression is.
    """
    def __init__(self, variables, arrays):
        self.variables = variables
        self.arrays = arrays
        self.is_secret = False

    def visit_Assign(self, node):
        self.visit(node.targets[0])
        self.visit(node.value)

    def visit_Call(self, node):
        for a in node.args:
            self.visit(a)

    def visit_BinOp(self, node):
        self.visit(node.left)
        self.visit(node.right)

    def visit_Name(self, node):
        # check if variable is secret
        if node.id in self.variables and self.variables[node.id]['isSecret']:
            self.is_secret = True
        if node.id in self.arrays and self.arrays[node.id]['isSecret']:
            self.is_secret = True
        

    def check_secrecy(self, node):
        self.visit(node)
        return self.is_secret
