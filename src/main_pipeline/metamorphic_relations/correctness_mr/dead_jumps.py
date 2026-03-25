from ast import *

from src.global_utils import config
from ..mr_interface import MetamorphicRelation, MutationNotPossibleException
from ..utils import generate_false_test
from src.main_pipeline.intermediate_representation import ir_ast

class DeadJumpsMutation(MetamorphicRelation):

    class DeadJumpMutationTransformer(NodeTransformer):
        # this is a list of nodes before which we want to insert a dead jump
        nodes_to_mutate = []
        local_random = None
        possible_jumps = []

        def __init__(self, nodes_to_mutate, local_random, jumps):
            self.nodes_to_mutate = nodes_to_mutate
            self.local_random = local_random
            self.possible_jumps = jumps

        def generate_return_value(self, input_state):
            possible_values = [Constant(0)]
            possible_values += [Name(id=n) for n in input_state["variables"].keys()]
            for array_name, info in input_state["arrays"].items():
                possible_values += [Subscript(value=Name(id=array_name), slice=Constant(l)) for l in range(info["length"])]
            return self.local_random.choice(possible_values)

        def build_dead_jump(self, body, state):
            # we can't use secrets in guards if we use ezpc
            use_secrets = config.get("ALLOW_SECRET_GUARDS")
            test = generate_false_test(state, config.get("DEAD_JUMPS_EXPRESSION_MIN_DEPTH"), config.get("DEAD_JUMPS_EXPRESSION_MAX_DEPTH"), self.local_random, use_secrets=use_secrets)

            return If(
                test=test,
                body=body,
                orelse=[]
            )
        
        def visit_function(self, node):
            self.generic_visit(node)

            # do nothing if we don't want to mutate here
            if node not in self.nodes_to_mutate:
                return node
            
            # in order to include currently visible variables in the guard, we need the current state
            input_state = ir_ast.get_state_before_statement(node)
            
            # we can only use break and continue if we are inside a loop
            possible_jumps_for_this_node = self.possible_jumps
            if ir_ast.get_parent_loop(node) == None:
                possible_jumps_for_this_node = [dj for dj in possible_jumps_for_this_node if not isinstance(dj, (Break, Continue))]

            jump = self.local_random.choice(possible_jumps_for_this_node)
            if isinstance(jump, Return):
                # return a random variable, array element or constant
                jump = Return(value=self.generate_return_value(input_state))
            jump.state = input_state

            dead_jump_node = self.build_dead_jump([jump], input_state)

            # set metadata
            dead_jump_node.state = input_state
            dead_jump_node.willExecute = False

            copy_location(dead_jump_node, node)
            fix_missing_locations(dead_jump_node)
            ir_ast.add_parent_attributes(dead_jump_node)
            
            # insert dead jump before node
            return [dead_jump_node, node]
        
        def visit_Assign(self, node):
            return self.visit_function(node)

        def visit_For(self, node):
            return self.visit_function(node)

        def visit_If(self, node):
            return self.visit_function(node)


    def mutate(self, tree, number_of_mutations):
        jumps = [Break(), Continue(), Return()]

        # silph does not support break or continue
        if "silph" in config.get("SUPPORTED_DSL"):
            jumps = [j for j in jumps if not isinstance(j, (Break, Continue))]

        # early return and continue not possible in MP-SPDZ
        if "mpspdz" in config.get("SUPPORTED_DSL"):
            jumps = [j for j in jumps if not isinstance(j, (Return, Continue))]

        # ezpc supports no early returns, breaks or continue
        if len(jumps) == 0 or "ezpc" in config.get("SUPPORTED_DSL"):
            raise MutationNotPossibleException(f"No jumps possible for this DSL.")
        
        # get relevant nodes before which we can insert the dead jump.
        relevantNodes = []
        for node in walk(tree):
            # ignore dead nodes since we only want to insert in live regions (if configured in config)
            if not config.get("MUT_DEAD_CODE") and not ir_ast.is_live(node):
                continue

            if isinstance(node, (Assign, For, If)):
                # only append the node if we either have a jump that does not have to be in a loop (return) or if we are in a loop (where break and continue also work)
                if len([jmp for jmp in jumps if not isinstance(jmp, (Break, Continue))]) != 0 or ir_ast.get_parent_loop(node) != None:
                    relevantNodes.append(node)

        # randomly pick the specified numbers of nodes to mutate
        if len(relevantNodes) < number_of_mutations:
            raise MutationNotPossibleException(f"Not enough nodes to mutate. Available nodes: {len(relevantNodes)}. Desired number of mutations: {number_of_mutations}")
        nodes_to_mutate = self.local_random.sample(relevantNodes, number_of_mutations)

        

        # apply transformations to selected nodes
        new_tree = self.DeadJumpMutationTransformer(nodes_to_mutate, self.local_random, jumps).visit(tree)
        fix_missing_locations(new_tree)
        ir_ast.add_parent_attributes(new_tree)
        return new_tree
