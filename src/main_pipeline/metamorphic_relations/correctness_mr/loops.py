from ast import *

from src.global_utils import config
from src.global_utils.global_utils import random_string
from ..mr_interface import MetamorphicRelation, MutationNotPossibleException
from src.main_pipeline.intermediate_representation import ir_ast

class LoopsMutation(MetamorphicRelation):

    class LoopMutationTransformer(NodeTransformer):
        # this is a list of lists of nodes to wrap in loops.
        # If one element of this list contains multiple nodes, we want to wrap both in the same loop.
        # To do this, we insert the new loop containing all desired nodes in place of the *first* node in the list.
        # All other nodes are deleted (since they are already in the loop)
        nodes_to_mutate = []

        def __init__(self, nodes_to_mutate, tree, local_random):
            self.nodes_to_mutate = nodes_to_mutate
            self.tree = tree
            self.local_random = local_random

        def get_node_list(self, node):
            for node_list in self.nodes_to_mutate:
                if node in node_list:
                    return node_list
            return None

        def build_loop_node(self, body, range_arg, iterator = None):
            iter_node_name = iterator if iterator != None else "_l"
            res = For(
                target=Name(id=iter_node_name, ctx=Load()),
                iter=Call(
                    func=Name(id="range", ctx=Load()),
                    args=[range_arg],
                    keywords=[]
                ),
                body=body,
                orelse=[]
            )
            return res

        def generate_one_iteration_loop(self, nodes):
            range_arg = Constant(1)
            # randomly either use a public or a secret 1
            # note that when we create programs for Silph and ezpc, we can only use constants
            if not ("silph" in config.get("SUPPORTED_DSL") or "ezpc" in config.get("SUPPORTED_DSL")) and self.local_random.random() < 0.5:
                # check if the helper input that is always 1 is an array or a variable
                variables, arrays = ir_ast.get_available_vars_after_statement(nodes[0])
                helper_input_name = config.get("HELPER_INPUT_ONE")
                if helper_input_name in variables:
                    range_arg = Name(id=helper_input_name, ctx=Load())
                elif helper_input_name in arrays:
                    idx = self.local_random.choice(list(range(arrays[helper_input_name]["length"])))
                    range_arg = Subscript(value=Name(id=helper_input_name, ctx=Load()), slice=Constant(idx))
            return self.build_loop_node(nodes, range_arg)

        def generate_multiple_iteration_loop(self, nodes):
            # how many iterations the loop should have
            iterations = self.local_random.randint(2,config.get("MAX_LOOP_ITERATIONS"))
            range_arg = Constant(iterations)
            # iteration in which the code is executed
            iteration_for_execution = self.local_random.randint(0,iterations-1)
            loop_iterator_name = "loop_mr_" + random_string(self.local_random, 6)

            # loop body. Ensures the code is only executed once
            #   if loop_iterator == iteration_for_execution:
            #       <body>
            #   else:
            #       <do nothing>
            loop_body = If(
                test=Compare(
                    left=Name(id=loop_iterator_name, ctx=Load()),
                    ops=[Eq()],
                    comparators=[Constant(iteration_for_execution)]
                ),
                body=nodes,
                orelse=[]
            )

            # set the state
            # the state after the if (and also after the loop) is the state after the last node
            available_vars, available_arrays = ir_ast.get_available_vars_after_statement(nodes[-1])
            state = {
                "variables": available_vars,
                "arrays": available_arrays,
                "isReadonly": False,
            }
            loop_body.state = state
            loop_body.willExecute = True
            return self.build_loop_node([loop_body], range_arg, loop_iterator_name)

        def get_involved_vars(self, expr):
            result = []
            class GetVariablesVisitor(NodeVisitor):
                def visit_Name(self, node):
                    result.append(node)
            GetVariablesVisitor().visit(expr)
            return [r.id for r in result]

        def is_idempotent(self, nodes):
            if len(nodes) != 1:
                return False
            node = nodes[0]
            if not isinstance(node, Assign):
                return False
            
            target = node.targets[0]

            # if we assign to a field in an array, the assignment is idempotent if:
            #   - the array is not in the value expression at all
            #   - the array is in the value expression, but not this specific field
            if isinstance(target, Subscript):
                return False

            # if this assignment involves only one atom, id is idempotent (e.g. `x = 1`, `x = y`, `x = x`)
            if isinstance(node.value, Name) or isinstance(node.value, Constant):
                return True
            
            # expressions of the form `x,y = <expression>` are not supported
            if len(node.targets) != 1:
                return False

            involved_vars = self.get_involved_vars(node.value)

            # if the expression involves more than one atom, it is idempotent if the variable we assign to is not involved
            if isinstance(target, Name) and target.id not in involved_vars:
                return True

            return False

        def generate_idempotent_loop(self, nodes):
            if not self.is_idempotent(nodes):
                return None
            iterations = self.local_random.randint(2,config.get("MAX_LOOP_ITERATIONS"))
            range_arg = Constant(iterations)
            return self.build_loop_node(nodes, range_arg)


        def visit_function(self, node):
            node_list = self.get_node_list(node)
            # if we don't want to mutate this node
            if node_list == None:
                self.generic_visit(node)
                return node

            # if this is not the first node in the list, delete it
            if node_list.index(node) != 0:
                return None
            
            # if this is the first node in the list, insert the whole node_list in a new loop

            # we now have a few options:
            #   1) if the loop content is idempotent, we can wrap everything in a loop that executes multiple times.
            #   2) wrap the nodes in a loop that runs multiple times but only executes the code in one iteration.
            #   3) wrap the code in a loop that executes exactly once

            loop_node = None

            # try again until it works
            while loop_node == None:            
                loop_node = self.local_random.choice([
                    self.generate_idempotent_loop,
                    self.generate_multiple_iteration_loop,
                    self.generate_one_iteration_loop,
                ])(node_list)

            # set the state
            # the state after the loop is the state after the last node
            available_vars, available_arrays = ir_ast.get_available_vars_after_statement(node_list[-1])

            loop_state = {
                "variables": available_vars,
                "arrays": available_arrays,
                "isReadonly": False,
            }
            loop_node.state = loop_state

            loop_node.willExecute = True
            loop_node.iter.isReadonly = True
            loop_node.target.isReadonly = True

            copy_location(loop_node, node)
            fix_missing_locations(loop_node)
            ir_ast.add_parent_attributes(loop_node)
            
            self.generic_visit(node)
            return loop_node
        
        def visit_Assign(self, node):
            return self.visit_function(node)

        def visit_For(self, node):
            return self.visit_function(node)

        def visit_If(self, node):
            return self.visit_function(node)



    class LoopNodeVisitor(NodeVisitor):
        """Extracts nodes that can be enclosed in a loop without changing semantics."""
        def __init__(self):
            self.result_nodes = []
            super().__init__()

        def visit_Assign(self, node):
            vars_for_line, _ = ir_ast.get_available_vars_before_statement(node)
            target = node.targets[0]
            # if this variable is already available in this line,
            # it is not a new declaration and therefore a valid target
            if isinstance(target, Name) and node.targets[0].id in vars_for_line:
                self.result_nodes.append(node)
            
            # if this is a subscript, the array has to already exists (you can't have a line x[0] = ... before declaring x)
            if isinstance(target, Subscript):
                self.result_nodes.append(node)

        
        def visit_For(self, node):
            # loops can't declare new variables that are visible outside of the loop,
            # so enclosing a loop in another loop should be no problem
            self.result_nodes.append(node)
            # also visit the body of the loop
            self.generic_visit(node)
        
        def visit_If(self, node):
            # branches can't declare new variables that are visible outside,
            # so enclising a branch in a loop should be no problem
            self.result_nodes.append(node)
            # also visit the body
            self.generic_visit(node)

    def get_valid_subsets(self, relevant_nodes):
        valid_subsets = []
        n = len(relevant_nodes)

        def are_siblings(node1, node2):
            # Check if node1 and node2 have the same parent
            return node1.parent == node2.parent

        def are_neighbors(node1, node2):
            return ir_ast.get_previous_sibling(node1) == node2 or ir_ast.get_previous_sibling(node2) == node1

        for i in range(n):
            for j in range(i + 1, n):
                subset = relevant_nodes[i:j + 1]
                if all(are_siblings(subset[k], subset[k + 1]) and are_neighbors(subset[k], subset[k + 1]) for k in range(len(subset) - 1)):
                    valid_subsets.append(subset)
        
        return valid_subsets

    def mutate(self, tree, number_of_mutations):
        # get relevant nodes that can be enclosed in a loop without changing semantics.
        # e.g. no variable declarations
        loop_node_visitor = self.LoopNodeVisitor()
        loop_node_visitor.visit(tree)
        # only consider nodes where the line is not marked as read-only
        relevantNodes = [node for node in loop_node_visitor.result_nodes if not ir_ast.is_readonly(node)]
        valid_subsets = self.get_valid_subsets(relevantNodes)

        # either wrap single nodes or clusters
        sets = [[n] for n in relevantNodes] + valid_subsets
        # if so configured, only consider sets where at least one node is live
        to_be_mutated = [s for s in sets if config.get("MUT_DEAD_CODE") or any(ir_ast.is_live(node) for node in s)]

        # randomly pick the specified numbers of nodes to mutate
        if len(to_be_mutated) < number_of_mutations:
            raise MutationNotPossibleException(f"Not enough nodes to mutate. Available nodes: {len(relevantNodes)}. Desired number of mutations: {number_of_mutations}")
        nodes_to_mutate = self.local_random.sample(to_be_mutated, number_of_mutations)

        # apply transformations to selected nodes
        new_tree = self.LoopMutationTransformer(nodes_to_mutate, tree, self.local_random).visit(tree)
        fix_missing_locations(new_tree)
        ir_ast.add_parent_attributes(new_tree)
        return new_tree

