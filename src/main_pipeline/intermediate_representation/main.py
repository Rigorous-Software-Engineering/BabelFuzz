import ast
from src.global_utils import config
import copy

# new ast wrapper object
ir_ast = ast

# constants
PARENT = "parent"
IS_READONLY = "isReadonly"

# nodes that represent lines of code.
# A BinOp is for example not a top level statement since it is always part of e.g. an assignment etc.
TOP_LEVEL_STATEMENTS = (ir_ast.Assign, ir_ast.If, ir_ast.For, ir_ast.Module, ir_ast.FunctionDef, ir_ast.Return)


def add_parent_attributes(tree):
    """adds backpointer to the ast tree"""
    for node in ir_ast.walk(tree):
        for child in ir_ast.iter_child_nodes(node):
            child.parent = node

def is_readonly(node):
    """
    Checks if the MRs can modify this node.
    The nodes we are interested in are Assign, If, For, Module.
    If we reach one of those nodes and have not encountered a IS_READONLY flag that is True,
        we can assume that we can modify this node.
    """
    if hasattr(node, IS_READONLY):
        return node.isReadonly

    # if we reached a top level statement and have encountered no flag
    if isinstance(node, TOP_LEVEL_STATEMENTS):
        return False

    # traverse tree upwards
    return is_readonly(node.parent)

def is_live(node):
    """Checks if this node will be executed"""

    if isinstance(node, ir_ast.Module):
        return True

    # get the top-level statement of this node
    this_node = get_toplevel_node(node)
    
    # get parent toplevel (will be either an if, for, function definition or module)
    parent_top_level_node = get_toplevel_node(this_node.parent)

    # if this node is enclosed in an if
    if isinstance(parent_top_level_node, ir_ast.If):
        # if this node is in the then branch
        if this_node in parent_top_level_node.body:
            return parent_top_level_node.willExecute and is_live(parent_top_level_node)
        # if this node is in the else branch
        return not parent_top_level_node.willExecute and is_live(parent_top_level_node)
    
    if isinstance(parent_top_level_node, ir_ast.For):
        return parent_top_level_node.willExecute and is_live(parent_top_level_node)


    return True

def get_variables(node):
    return node.state["variables"]

def get_arrays(node):
    return node.state["arrays"]

def get_toplevel_node(node):
    if isinstance(node, TOP_LEVEL_STATEMENTS):
        return node
    return get_toplevel_node(node.parent)

def get_parent_loop(node):
    """
    Returns the closest For loop that encloses this node.
    Returns None if there is no such loop.
    """
    parent = node.parent
    if isinstance(parent, ir_ast.Module):
        return None
    if isinstance(parent, ir_ast.For):
        return parent
    return get_parent_loop(node.parent)

def get_parent_of_type(node, parent_type):
    parent = node.parent
    if isinstance(parent, ir_ast.Module):
        return None
    if isinstance(parent, parent_type):
        return parent
    return get_parent_of_type(node.parent, parent_type)

def get_previous_sibling(node):
    if isinstance(node, ir_ast.Module):
        return node
    
    if not hasattr(node, 'parent'):
        raise ValueError("Node does not have a parent attribute. Ensure add_parent_attributes has been called.")

    parent = node.parent
    bodies = []

    # Check if the parent has a body or orelse attribute
    if hasattr(parent, 'body'):
        bodies.append(parent.body)
    if hasattr(parent, 'orelse'):
        bodies.append(parent.orelse)

    for body in bodies:
        for i, child in enumerate(body):
            if child == node:
                if i == 0:
                    # If the node is the first statement, return the statement before the parent node
                    return get_previous_sibling(parent)
                return body[i - 1]

    raise ValueError("Node is not found in its parent's body or orelse.")

def get_available_vars_before_statement(node):
    """
    Returns all available variables that are defined before this statement.
    If the node is e.g. an Assign that defines a new variable, this variable should *not* be returned (since it is not yet defined)
    """
    # first of all, get the toplevel statement this node belongs to
    statement = get_toplevel_node(node)
    # if isinstance(statement, ir_ast.Module):
    #     return {}
    
    # get the sibling of `statement` that is executed before it
    sibling = get_previous_sibling(statement)
    # return variables and arrays visible after the sibling statement was executed
    return (get_variables(sibling), get_arrays(sibling))

def get_state_before_statement(node):
    """
    Returns the program state before statement this node belongs to has been executed.
    """
    # first of all, get the toplevel statement this node belongs to
    statement = get_toplevel_node(node)
    # get the sibling of `statement` that is executed before it
    sibling = get_previous_sibling(statement)
    return sibling.state

def get_available_vars_after_statement(node):
    statement = get_toplevel_node(node)
    return (get_variables(statement), get_arrays(statement))

def get_all_inputs(tree):
    class InputVisitor(ir_ast.NodeVisitor):
        result = {}
        def __init__(self):
            self.result = {}
        def visit(self, node):
            if hasattr(node, "state"):
                 for k,v in node.state["variables"].items():
                    # only interested in inputs
                    if "isInput" not in v: continue
                    # if this is the first input recorded for this party
                    party = v["party"]
                    if party not in self.result:
                        self.result[party] = {k: v}
                        continue
                    # if this input has already been recorded
                    if k in self.result[party]: continue
                    self.result[party][k] = v
            self.generic_visit(node)

    visitor = InputVisitor()
    visitor.visit(tree)
    return visitor.result

def get_all_names(tree):
    class NameVisitor(ir_ast.NodeVisitor):
        result = []
        def __init__(self):
            self.result = []
        def visit_Name(self, node):
            self.result.append(node.id)

    visitor = NameVisitor()
    visitor.visit(tree)
    return list(set(visitor.result))

def is_variable_input(variable_name, node):
    variables = get_variables(get_toplevel_node(node))
    return variable_name in variables and "isInput" in variables[variable_name] and variables[variable_name]["isInput"]

def get_party_for_input_variable(variable_name, node):
    variables = get_variables(get_toplevel_node(node))
    if is_variable_input(variable_name, node):
        return variables[variable_name]["party"]

def insert_array(tree, array_name, length, isSecret, isOram):
    """Add a new array to the beginning of the main function."""
    if not isinstance(tree, ir_ast.Module):
        raise Exception(f"Error in insert_helper_input: Expected ast Module, got {tree}")

    # check if this array has already been added. Also, extract main function.
    main_function_def = None
    move_array = False
    for node in ir_ast.walk(tree):
        if isinstance(node, ir_ast.Name) and node.id == array_name:
            # if the array has alrewady been inserted, move it to the start of the main function
            move_array = True
        if isinstance(node, ir_ast.FunctionDef) and node.name == config.get("MPC_MAIN_FUNCTION_NAME"):
            main_function_def = node
    
    if main_function_def == None:
        raise Exception("Error in insert_helper_input: found no main function definition")
    
    if move_array:
        return move_array_to_start(tree, array_name)

    array_node = ir_ast.Assign(
        targets=[ir_ast.Name(id=array_name, ctx=ir_ast.Store())],
        value=ir_ast.List(
            elts=[ir_ast.Constant(0)] * length,
        ),
    )

    # append node at the beginning of the main function body
    main_function_def.body = [array_node] + main_function_def.body
    
    # copy state
    array_node.state = copy.deepcopy(main_function_def.state)

    add_parent_attributes(tree)
    ir_ast.fix_missing_locations(tree)

    # this node should not be touched by MRs
    array_node.isReadonly = True

    # adjust state information in other nodes
    new_node_state_enty = {
        "values": [0] * length,
        "length": length,
        "isSecret": isSecret,
        "secretIndices": isOram,
    }
    for node in ir_ast.walk(main_function_def):
        # this adds the array information to all (relevant) nodes of the function body.
        # works since the new array is the first statement of the body.
        if hasattr(node, "state") and node != main_function_def:
            new_state = copy.deepcopy(new_node_state_enty)
            node.state["arrays"][array_name] = new_state

def move_array_to_start(tree, array_name):
    """move the definition of the array with name `array_name` and move it to the start of the main function."""
    main_function_def = None
    for node in ir_ast.walk(tree):
        if isinstance(node, ir_ast.Assign) and isinstance(node.targets[0], ir_ast.Name) and node.targets[0].id == array_name:
            array_def = node
        if isinstance(node, ir_ast.FunctionDef) and node.name == config.get("MPC_MAIN_FUNCTION_NAME"):
            main_function_def = node
    
    if array_def == None:
        raise Exception("array definition not found in tree")
    
    main_function_def.body = [array_def] + [n for n in main_function_def.body if n != array_def]


def change_array_size(tree, array_name, new_size, isSecret, isOram):
    class ArraySizeTransformer(ir_ast.NodeTransformer):
        def visit_Assign(self, node):
            if not isinstance(node.targets[0], ir_ast.Name) or not node.targets[0].id == array_name:
                return node
            const = ir_ast.Constant(0)
            node.value = ir_ast.List(
                elts=[copy.deepcopy(const) for _ in range(new_size)],
            )
            return node

    transformer = ArraySizeTransformer()
    transformer.visit(tree)
    add_parent_attributes(tree)
    ir_ast.fix_missing_locations(tree)


def insert_helper_input(tree, input_name, value, party):
    """Add a new input to the program. Updates the states of all nodes."""
    if not isinstance(tree, ir_ast.Module):
        raise Exception(f"Error in insert_helper_input: Expected ast Module, got {tree}")

    # check if this input has already been added
    all_inputs = get_all_inputs(tree)
    for party, party_inputs in all_inputs.items():
        if input_name in party_inputs:
            return

    main_function_def = None
    for node in ir_ast.walk(tree):
        if isinstance(node, ir_ast.FunctionDef) and node.name == config.get("MPC_MAIN_FUNCTION_NAME"):
            main_function_def = node
            break
    
    if main_function_def == None:
        raise Exception("Error in insert_helper_input: found no main function definition")
    
    input_node = ir_ast.Assign(
        targets=[ir_ast.Name(id=input_name, ctx=ir_ast.Store())],
        value=ir_ast.Constant(value),
    )

    # append node at the beginning of the main function body
    main_function_def.body = [input_node] + main_function_def.body
    
    # copy state
    input_node.state = copy.deepcopy(main_function_def.state)

    new_node_state_enty = {
        "value": value,
        "isSecret": True,
        "isInput": True,
        "party": party,
    }

    add_parent_attributes(tree)
    ir_ast.fix_missing_locations(tree)

    # add new input to the states of all nodes of the body of the main function
    for node in ir_ast.walk(main_function_def):
        if not isinstance(node, ir_ast.FunctionDef) and hasattr(node, "state"):
            node.state["variables"][input_name] = copy.deepcopy(new_node_state_enty)

    # this node should not be touched by MRs
    input_node.isReadonly = True
    # MRs sometimes do modify inputs. Helper inputs should be an exception though
    input_node.isHelperInput = True

class SecrecyVisitor(ir_ast.NodeVisitor):
    """
    Used to check if an expression is secret.
    Visits all involved Names and checks secrecy value.
    """
    def __init__(self):
        self.is_secret = False

    def is_variable_secret(self, var_name, node):
        # get variables *after* this line to check if var is secret
        vars_after_line, arrays_after_line = ir_ast.get_available_vars_after_statement(node)
        # this can for example happen when function calls are involved in an expression
        if var_name in vars_after_line:
            return vars_after_line[var_name]["isSecret"]
        if var_name in arrays_after_line:
            return arrays_after_line[var_name]["isSecret"]
        return False

    def visit_Name(self, node):
        # check if variable is secret
        if self.is_variable_secret(node.id, node):
            self.is_secret = True

    def check_secrecy(self, node):
        self.is_secret = False
        self.visit(node)
        return self.is_secret


# add additional functions to ast wrapper
ir_ast.get_toplevel_node = get_toplevel_node
ir_ast.add_parent_attributes = add_parent_attributes
ir_ast.is_readonly = is_readonly
ir_ast.is_live = is_live
ir_ast.get_variables = get_variables
ir_ast.get_parent_loop = get_parent_loop
ir_ast.get_parent_of_type = get_parent_of_type
ir_ast.get_previous_sibling = get_previous_sibling
ir_ast.get_available_vars_before_statement = get_available_vars_before_statement
ir_ast.get_available_vars_after_statement = get_available_vars_after_statement
ir_ast.get_all_inputs = get_all_inputs
ir_ast.get_all_names = get_all_names
ir_ast.is_variable_input = is_variable_input
ir_ast.get_party_for_input_variable = get_party_for_input_variable
ir_ast.get_state_before_statement = get_state_before_statement
ir_ast.insert_helper_input = insert_helper_input
ir_ast.insert_array = insert_array
ir_ast.change_array_size = change_array_size
