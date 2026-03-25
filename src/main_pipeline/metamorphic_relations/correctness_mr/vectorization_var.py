from ast import *
import copy

from src.global_utils import config
from src.main_pipeline.intermediate_representation import ir_ast
from ..mr_interface import MetamorphicRelation, MutationNotPossibleException

class VectorizationVarMutation(MetamorphicRelation):
    number_of_mutations = 1

    class VectorizationVarMutationTransformer(NodeTransformer):
        names_to_mutate = []
        local_random = None
        
        # the npdes that have already been stored in the helper array
        nodes_stored = {}

        def __init__(self, names_to_mutate, tree, local_random):
            self.names_to_mutate = names_to_mutate
            self. tree = tree
            self.local_random = local_random
            self.nodes_stored = {}
        

        def visit_Assign(self, node):
            if not isinstance(node.targets[0], Name):
                self.generic_visit(node)
                return node
            
            target = node.targets[0]

            if target.id not in self.names_to_mutate:
                self.generic_visit(node)
                return node

            # if we have already visited, this is a reassignment
            if target.id in self.nodes_stored:
                # assign the new value to all fields of the array
                array_name = self.nodes_stored[target.id]["array_name"]
                array_length = self.nodes_stored[target.id]["length"]
                new_val_node = self.visit(node.value)

                # `x[:] = [new_val] * array_length`
                new_assign = Assign(
                    targets=[Subscript(
                        value=Name(id=array_name, ctx=Load()),
                        slice=Slice()
                    )],
                    value=BinOp(
                        left=List(elts=[new_val_node]),
                        op=Mult(),
                        right=Constant(array_length)
                    )
                )
                new_assign.state = copy.deepcopy(node.state)
                copy_location(new_assign, node)
                ir_ast.add_parent_attributes(new_assign)

                return new_assign
            
            # this is the first assignment of the node
            # we replace e.g. `x = 42` with `x = [42, 42, 42]`

            # name of the new array
            array_name = target.id

            # choose random length
            min_len = config.get("VECTORIZATION_MIN_ARRAY_LENGTH")
            max_len = config.get("VECTORIZATION_MAX_ARRAY_LENGTH") + 1
            array_len = self.local_random.choice(range(min_len,max_len))

            # store the node locally
            self.nodes_stored[target.id] = {
                "array_name": array_name,
                "length": array_len,
            }
            
            # build new assignment node
            new_val_node = self.visit(node.value)
            # if the variable we replace is an input, it's easier to leave it in the program
            #   and assign its value to every field of the new array
            isInput = "isInput" in node.state["variables"][target.id] and node.state["variables"][target.id]["isInput"]            
            if isInput:
                new_val_node = Name(id="mrvv_" + target.id, ctx=Load())
            new_node = Assign(
                targets=[Name(id=array_name, ctx=Store())],
                value=List(elts=[copy.deepcopy(new_val_node) for _ in range(array_len)])
            )

            new_node.state = copy.deepcopy(node.state)
            copy_location(new_node, node)
            ir_ast.add_parent_attributes(new_node)

            # leave the old input variable in the program
            if isInput:
                helper_input_name = "mrvv_" + target.id
                helper_node = copy.deepcopy(node)
                new_helper_variable_state = copy.deepcopy(node.state)
                # has to be marked as an input, just like the variable we replace
                new_helper_variable_state["variables"][helper_input_name] = copy.deepcopy(new_helper_variable_state["variables"][target.id])
                del new_helper_variable_state["variables"][target.id]
                helper_node.state = new_helper_variable_state

                helper_node.isReadonly = True
                helper_node.targets[0].id = helper_input_name

                new_node.isReadonly = True
                return [helper_node, new_node]
            return new_node


        def visit_Name(self, node):
            if node.id not in self.names_to_mutate:
                return node
            
            # if we have not already visited the node in the visit_Assign function, skip this
            if node.id not in self.nodes_stored:
                return node

            # we have replaced the variable `x` with an array that has the same value for all fields.
            # so whenever we want to read the value of `x`, we read a random field of the new array
            array_name = self.nodes_stored[node.id]["array_name"]
            array_length = self.nodes_stored[node.id]["length"]
            idx = self.local_random.choice(list(range(array_length)))

            new_node = Subscript(
                value=Name(id=array_name),
                slice=Constant(idx),
                ctx=Load()
            )

            copy_location(new_node, node)
            ir_ast.add_parent_attributes(new_node)
            return new_node


    def mutate(self, tree, number_of_mutations):
        # walk the ast, find arithmetic operations
        relevantNames = []
        for node in walk(tree):
            # if this operation is in a dead region, don't mutate it (if configured in config)
            if not config.get("MUT_DEAD_CODE") and not ir_ast.is_live(node):
                continue
            
            # only store variables that are not arrays
            if not isinstance(node, Assign) or not isinstance(node.targets[0], Name) or isinstance(node.value, List):
                continue

            # helper inputs should not be modified since other MRs rely on them
            if hasattr(node, "isHelperInput") and node.isHelperInput == True:
                continue

            # find out if this is a new assignment
            variables, _arrays = ir_ast.get_available_vars_before_statement(node)
            if node.targets[0].id in variables:
                continue
            
            # don't consider read-only nodes (except inputs)
            if ir_ast.is_readonly(node) and not ir_ast.is_variable_input(node.targets[0].id, node):
                continue

            relevantNames.append(node.targets[0].id)

        # randomly pick the specified numbers of nodes to mutate
        if len(relevantNames) < number_of_mutations:
            raise MutationNotPossibleException(f"Not enough nodes to mutate. Available nodes: {len(relevantNames)}. Desired number of mutations: {number_of_mutations}")
        names_to_mutate = self.local_random.sample(relevantNames, number_of_mutations)

        # apply transformations to selected nodes
        transformer = self.VectorizationVarMutationTransformer(names_to_mutate, tree, self.local_random)
        transformer.visit(tree)

        # adjust the state information of all nodes in the new tree
        arrays_for_mutated_vars = transformer.nodes_stored
        for ntm in names_to_mutate:

            array_info = arrays_for_mutated_vars[ntm]
            array_name = array_info["array_name"]
            array_length = array_info["length"]

            def update_state(n):
                new_state = copy.deepcopy(n.state)

                if not ntm in n.state["variables"]:
                    return
                
                # get infos about the current state of the variable we want to replace
                v = new_state["variables"][ntm]["value"]
                # secrecy of the new array elements is the same as the secrecy value of the old variable
                isSecret = n.state["variables"][ntm]["isSecret"]

                new_array_state_enty = {
                    "values": [v] * array_length,
                    "length": array_length,
                    "isSecret": isSecret,
                    "secretIndices": isSecret and config.get("USE_ORAM") and config.get("VECTORIZATIONS_USE_ORAM"), # oram only possible if contents are secret
                }

                # delete entry of variable we replaced
                del new_state["variables"][ntm]
              
                # the chosen helper array has now the old variable value in the spot where we stored the variable
                new_state["arrays"][array_name] = new_array_state_enty
                n.state = new_state

            # `x` has to be removed from all states
            # the array we replaced `x` with has to be added everywhere `x` was previously visible
            for n in ir_ast.walk(tree):
                if hasattr(n, "state"):
                    update_state(n)

        return tree
