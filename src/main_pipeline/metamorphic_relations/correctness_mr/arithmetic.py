from ast import *
from src.global_utils import config
from src.main_pipeline.intermediate_representation import ir_ast
from ..mr_interface import MetamorphicRelation, MutationNotPossibleException
from ..utils import synthesize_number_simple

# arithmetic mutations that do not change the original semantics
# e.g. `x = <expr>` becomes `x = (<expr>) * 1` or `x = (<expr>) + 0`
class ArithmeticMutation(MetamorphicRelation):
    # allows multiple mutations at once 
    number_of_mutations = 1

    class ArithmeticMutationTransformer(NodeTransformer):
        nodes_to_mutate = []
        local_random = None

        def __init__(self, nodes_to_mutate, tree, local_random):
            self.nodes_to_mutate = nodes_to_mutate
            self. tree = tree
            self.local_random = local_random

        # used to get secrecy values for a given expression node
        # ensures that when we add redundant expressions to a public one,
        #   we don't accidentally make the result secret
        class ArithmeticVisitor(NodeVisitor):
            def __init__(self, variables, arrays):
                self.variables = variables
                self.arrays = arrays
                self.is_public = True

            def visit_BinOp(self, node):
                self.visit(node.left)
                self.visit(node.right)

            def visit_Name(self, node):
                # check if variable is secret
                if any([
                    (node.id in self.variables and self.variables[node.id]['isSecret']),
                    (node.id in self.arrays and self.arrays[node.id]['isSecret'])
                ]):
                    self.is_public = False

            def check_secrecy(self, node):
                self.visit(node)
                return self.is_public

        def get_helper_input(self, input_val, node):
            # check if the helper input that is always 1 is an array or a variable
            variables, _arrays = ir_ast.get_available_vars_after_statement(node)
            possible_helper_inputs = [name for name, val in config.get("HELPER_INPUTS", {}).items() if val == input_val]
            if len(possible_helper_inputs) == 0:
                raise Exception(f"no helper inputs with value {input_val} available")
            helper_input_name = possible_helper_inputs[0]
            if helper_input_name in variables:
                return Name(id=helper_input_name, ctx=Load())
            else:
                raise Exception(f"helper input {helper_input_name} not available for this node.")

        def gen_expression(self, node, op, other_val, is_commutative, availableVars, available_arrays, onlyPublic):
            other_expr = Constant(other_val)
            # if we can use secret values, we can also use a helper input
            # this assumes that this input is available
            if not onlyPublic and self.local_random.random() < 0.33:
                other_expr = self.get_helper_input(other_val, node)
            else:
                # otherwise, use either a constant or synthesize the number
                other_expr = self.local_random.choice([Constant(other_val), synthesize_number_simple(self.local_random, other_val, availableVars, available_arrays, onlyPublic)])
            # randomly put the other number on the left or right side if the operation is commutative
            l, r = (node, other_expr) if not is_commutative or self.local_random.choice([0, 1]) == 0 else (other_expr, node)
            new_node = BinOp(left=l, op=op, right=r)
            copy_location(new_node, node)
            fix_missing_locations(new_node)
            return new_node

        def visit_function(self, node):
            # also visit child nodes (for nested binary operations)
            self.generic_visit(node)
            if not node in self.nodes_to_mutate:
                return node
                
            availableVars, available_arrays = ir_ast.get_available_vars_before_statement(node)
            
            # check if we can use secret values in this expression
            is_expression_public = True
            top_level_node = ir_ast.get_toplevel_node(node)
            # if we are in a Subscript (in the index expression of an array access)
            subscript_parent = ir_ast.get_parent_of_type(node, Subscript)
            if subscript_parent != None:
                # get the name of the array
                array_name = subscript_parent.value.id
                # get info about the array
                _, arrays = ir_ast.get_available_vars_after_statement(subscript_parent)
                # this expression is inside the subscript of the array. This means it must be public if the array is not an ORAM
                is_expression_public = not arrays[array_name]["secretIndices"]
            elif isinstance(top_level_node, Assign):
                # if this is an assignment, we can check the whole expression
                is_expression_public = self.ArithmeticVisitor(availableVars, available_arrays).check_secrecy(top_level_node.value)
            else:
                # otherwise, we just check the node itself
                is_expression_public = self.ArithmeticVisitor(availableVars, available_arrays).check_secrecy(node)
            
            # create a new ast node that adds semantics-preserving arithmetic operations
            valid_ops = []
            # scheme: (operation AST node, other number, is commutative)
            op_map = {
                "*": (Mult(), 1, True),
                "+": (Add(), 0, True),
                "&": (BitAnd(), -1, True),
                "|": (BitOr(), 0, True),
                "**": (Pow(), 1, False),
                "//": (FloorDiv(), 1, False),
                ">>": (RShift(), 0, False),
                "<<": (LShift(), 0, False),
            }
            supported_ops = [op for op, _weight in config.get_nested(["OPS", "BIN_OPS"], {}).items()]
            for s,o in op_map.items():
                if s not in supported_ops:
                    continue
                if o[1] > config.get("MAX_INT_VAL") or o[1] < config.get("MIN_INT_VAL"):
                    continue

                # ezpc: don't append pow if node is secret. Pow only allows public operands
                if s == "**" and "ezpc" in config.get("SUPPORTED_DSL") and not is_expression_public:
                    continue

                valid_ops.append(o)

            chosen_op = self.local_random.choice(valid_ops)

            # special treatment for silph and ezpc: we can't use bit shifts where the right operand is secret
            if ("silph" in config.get("SUPPORTED_DSL") or "ezpc" in config.get("SUPPORTED_DSL")) and (isinstance(chosen_op[0], RShift) or isinstance(chosen_op[0], LShift)):
                    is_expression_public = True

            # in ezpc, we only allow public operands with pow
            if "ezpc" in config.get("SUPPORTED_DSL") and isinstance(chosen_op[0], Pow):
                    is_expression_public = True


            return self.gen_expression(node, chosen_op[0], chosen_op[1], chosen_op[2], availableVars, available_arrays, is_expression_public)

        def visit_BinOp(self, node):
            return self.visit_function(node)
        
        def visit_Constant(self, node):
            return self.visit_function(node)

    def mutate(self, tree, number_of_mutations):
        # walk the ast, find arithmetic operations
        relevantNodes = []
        for node in walk(tree):
            # if this operation is marked as read only or is in a dead region, don't mutate it (if configured in config)
            if ir_ast.is_readonly(node) or (not config.get("MUT_DEAD_CODE") and not ir_ast.is_live(node)):
                continue
            # only store arithmetic operations and constants
            if isinstance(node, BinOp) and isinstance(node.op, (Mult, Add, Sub, Div, Mod, Pow)):
                # we sometimes have expressions like `x = [42] * 3`. Skip those
                if isinstance(node.left, List) or isinstance(node.right, List):
                    continue
                relevantNodes.append(node)
            elif isinstance(node, Constant):
                # silph does not allow variables/arrays as the right operands for shifts.
                # make sure we don't violate this
                if "silph" in config.get("SUPPORTED_DSL"):
                    # get the closest parent shift operation
                    parent_binop = ir_ast.get_parent_of_type(node, BinOp)
                    while parent_binop != None and not isinstance(parent_binop.op, (LShift, RShift)):
                        parent_binop = ir_ast.get_parent_of_type(parent_binop, BinOp)
                    if parent_binop != None and isinstance(parent_binop.op, (LShift, RShift)):
                        # check if the node is on the right hand side
                        is_on_right = False
                        for n in walk(parent_binop.right):
                            if n == node:
                                is_on_right = True
                                break
                        # if the node is indeed on the right side of a shift, it is not a valid target for this MR
                        if is_on_right:
                            continue

                relevantNodes.append(node)

        # randomly pick the specified numbers of nodes to mutate
        if len(relevantNodes) < number_of_mutations:
            raise MutationNotPossibleException(f"Not enough nodes to mutate. Available nodes: {len(relevantNodes)}. Desired number of mutations: {number_of_mutations}")
        nodes_to_mutate = self.local_random.sample(relevantNodes, number_of_mutations)

        # apply transformations to selected nodes
        return self.ArithmeticMutationTransformer(nodes_to_mutate, tree, self.local_random).visit(tree)
