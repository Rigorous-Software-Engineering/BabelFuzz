from ast import *
import copy

from src.global_utils import config
from ..mr_interface import MetamorphicRelation, MutationNotPossibleException
from ..utils import generate_negative_iteration_node
from src.main_pipeline.intermediate_representation import ir_ast
from src.main_pipeline.codegen import create_body

class DeadLoopsMutation(MetamorphicRelation):

    class DeadLoopMutationTransformer(NodeTransformer):
        # this is a list of nodes before which we want to insert a dead loop
        nodes_to_mutate = []

        def __init__(self, nodes_to_mutate, local_random, tree):
            self.nodes_to_mutate = nodes_to_mutate
            self.local_random = local_random
            self.tree = tree

        def build_dead_loop(self, input_state, node):
            state = copy.deepcopy(input_state)
            # generate random code (that uses the currently available variables) for the dead loop body
            lines = self.local_random.randint(config.get("DEAD_LOOPS_MIN_LINES"), config.get("DEAD_LOOPS_MAX_LINES"))
            random_seed_body = self.local_random.randint(0,config.get("RANDOM_RANGE"))
            # avoid repeating variable names
            already_used_names = ir_ast.get_all_names(self.tree)

            # we can't really trust the state information for the helper arrays (the ones we inject for e.g. the vectorization MR).
            # reason: the vectorization MR has the disadvantage that the value assigned to an array is visible after the replaced variable does not exist anymore.
            #         because of that, we sometimes have the situation where a field in the helper array is 0 according to the state information, but in reality it has the value of the replaced variable.
            # Therefore, we set the values in the helper arrays to None if we are not sure if they are 0 or the value of the replaced variable.
            # Since the real value does not matter for dead code, we set these fields to 0 here
            state_for_body = copy.deepcopy(state)
            for arr in state_for_body["arrays"]:
                state_for_body["arrays"][arr]["values"] = [(0 if v == None else v) for v in state_for_body["arrays"][arr]["values"]]
            body = create_body(state_for_body, lines, random_seed_body, already_used_names)

            # the loop should have no iterations, so we generate a negative number or zero
            # using available variables
            use_variables = True
            if "silph" in config.get("SUPPORTED_DSL") or "ezpc" in config.get("SUPPORTED_DSL"):
                use_variables = False
            iterations = generate_negative_iteration_node(state, node, self.local_random, use_variables)
            
            res = For(
                target=Name(id="_dead_loop", ctx=Load()),
                iter=Call(
                    func=Name(id="range", ctx=Load()),
                    args=[iterations],
                    keywords=[]
                ),
                body=body,
                orelse=[]
            )
            ir_ast.add_parent_attributes(res)
            return res

        
        def visit_function(self, node):
            self.generic_visit(node)

            # do nothing if we don't want to mutate here
            if node not in self.nodes_to_mutate:
                return node
            
            # in order to include currently visible variables in the dead loop, we need the current state
            input_state = ir_ast.get_state_before_statement(node)
            loop_node = self.build_dead_loop(input_state, node)

            # set metadata
            loop_node.state = input_state
            loop_node.willExecute = False
            loop_node.iter.isReadonly = True
            loop_node.target.isReadonly = True

            copy_location(loop_node, node)
            fix_missing_locations(loop_node)
            ir_ast.add_parent_attributes(loop_node)
            
            # insert dead loop before node
            return [loop_node, node]
        
        def visit_Assign(self, node):
            return self.visit_function(node)

        def visit_For(self, node):
            return self.visit_function(node)

        def visit_If(self, node):
            return self.visit_function(node)


    def mutate(self, tree, number_of_mutations):
        # get relevant nodes before which we can insert the dead loop.
        relevantNodes = []
        for node in walk(tree):
            # ignore dead nodes since we only want to insert in live regions (if configured in config)
            if not config.get("MUT_DEAD_CODE") and not ir_ast.is_live(node):
                continue
            if isinstance(node, (Assign, For, If)) and not ir_ast.is_readonly(node):
                relevantNodes.append(node)

        # randomly pick the specified numbers of nodes to mutate
        if len(relevantNodes) < number_of_mutations:
            raise MutationNotPossibleException(f"Not enough nodes to mutate. Available nodes: {len(relevantNodes)}. Desired number of mutations: {number_of_mutations}")
        nodes_to_mutate = self.local_random.sample(relevantNodes, number_of_mutations)

        # apply transformations to selected nodes
        new_tree = self.DeadLoopMutationTransformer(nodes_to_mutate, self.local_random, tree).visit(tree)
        fix_missing_locations(new_tree)
        ir_ast.add_parent_attributes(new_tree)
        return new_tree
