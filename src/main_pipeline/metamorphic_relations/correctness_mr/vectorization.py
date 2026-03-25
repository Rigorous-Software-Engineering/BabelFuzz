from ast import *
import copy
from src.global_utils import config
from src.main_pipeline.intermediate_representation import ir_ast
from ..mr_interface import MetamorphicRelation, MutationNotPossibleException

class VectorizationMutation(MetamorphicRelation):
    number_of_mutations = 1

    class VectorizationMutationTransformer(NodeTransformer):
        names_to_mutate = []
        local_random = None
        
        # the nodes that have already been stored in the helper array
        nodes_stored = {}

        def __init__(self, names_to_mutate, tree, local_random):
            self.names_to_mutate = names_to_mutate
            self. tree = tree
            self.local_random = local_random
            self.nodes_stored = {}

        def visit_Assign(self, node):
            target = node.targets[0]
            
            # if this is an assignment to a name we don't want to mutate, skip this
            if not isinstance(target, Name) or target.id not in self.names_to_mutate:
                return self.generic_visit(node)
            
            # if we have already visited the first assignment of this variable, we just have to replace the names
            if target.id in self.nodes_stored:
                return self.generic_visit(node)
            
            # if we are here, this is the first assignment to the variable we want to mutate
            # get some information about it
            variables, _ = ir_ast.get_available_vars_after_statement(node)
            is_secret = variables[target.id]["isSecret"]
            is_input = "isInput" in node.state["variables"][target.id] and node.state["variables"][target.id]["isInput"]

            # choose a random helper array where the elements have the correct secrecy value
            # we will "move" the variable to this array
            helper_arrays = config.get("HELPER_ARRAYS")
            relevant_helper_arrays = [arr_name for arr_name, info in helper_arrays.items() if info["isSecret"] == is_secret]
            if len(relevant_helper_arrays) == 0:
                raise Exception(f"No helper arrays available with secrecy {is_secret}")
            array = self.local_random.choice(relevant_helper_arrays)
            # get the next free index of the array
            idx = self.tree.helper_array_indices[array]
            self.tree.helper_array_indices[array] += 1

            # store the information about the array and index we chose
            # so we can replace all occurences of the variable by the correct array accesses
            self.nodes_stored[target.id] = {
                "array_name": array,
                "idx": idx,
                "isSecret": is_secret
            }

            # we have to increase the size of the helper array by one, since we now store an additional element in it
            # this means that we have to replace the initialization node `array_0 = []` with e.g. `array_0 = [0]`
            helper_array_info = config.get("HELPER_ARRAYS")[array]
            # note: we only use secret indices (ORAM) if the contents of the array are also secret.
            ir_ast.change_array_size(self.tree, array, self.tree.helper_array_indices[array], helper_array_info["isSecret"], is_secret and config.get("HELPER_ARRAYS_USE_ORAM"))

            # if the variable we want to mutate is an input, we have to additionally leave a helper variable in the program
            # and assign the array field the value of the helper variable.
            # so if e.g. `x` with value 42 is an input and we want to move `x` to `array_0[0]`, we get the following:
            #   _x = 42
            #   array_0[0] = _x
            # this ensures that when we translate the program to e.g. MP-SPDZ, we don't have to worry about special cases when
            # assigning inputs.
            helper_node = None
            if is_input:
                helper_input_name = "mrv_" + target.id
                helper_node = copy.deepcopy(node)
                new_helper_variable_state = copy.deepcopy(node.state)
                # has to be marked as an input, just like the variable we replace
                new_helper_variable_state["variables"][helper_input_name] = copy.deepcopy(new_helper_variable_state["variables"][target.id])
                del new_helper_variable_state["variables"][target.id]
                helper_node.state = new_helper_variable_state

                helper_node.isReadonly = True
                helper_node.targets[0].id = helper_input_name
                new_val = Name(id=helper_node.targets[0].id)
            else:
                # if this is not an input, we just assign the value of the variable to the array.
                # so e.g. `x = 42` becomes `array_0[0] = 42`
                new_val = self.visit(node.value)
            
            new_node = Assign(
                targets=[Subscript(value=Name(id=array), slice=Constant(idx))],
                value=new_val
            )

            new_node.isReadonly = True

            # copy location, state information, parents to the new node
            new_node.state = copy.deepcopy(node.state)
            ir_ast.add_parent_attributes(new_node)
            new_node.parent = node.parent
            ir_ast.fix_missing_locations(new_node)

            if is_input:
                return [helper_node, new_node]
            
            return new_node


        def visit_Name(self, node):
            if node.id not in self.names_to_mutate:
                return node

            if node.id not in self.nodes_stored:
                raise Exception(f"{node.id} not in nodes_stored")
            array = self.nodes_stored[node.id]["array_name"]
            idx = self.nodes_stored[node.id]["idx"]
            new_node = Subscript(
                value=Name(id=array, ctx=Load()),
                slice=Constant(idx)
            )

            return new_node


    def mutate(self, tree, number_of_mutations):
        helper_arrays = config.get("HELPER_ARRAYS")

        # if not already done, store the current index of the heleper arrays in the ir
        if not hasattr(tree, "helper_array_indices"):
            tree.helper_array_indices = {arr_name: 0 for arr_name in helper_arrays}

        # walk the ast, find arithmetic operations
        relevantNames = []
        for node in walk(tree):
            # if this operation is marked as read only or is in a dead region, don't mutate it (if configured in config)
            if not config.get("MUT_DEAD_CODE") and not ir_ast.is_live(node):
                continue
            # only store variables that are not arrays
            if not isinstance(node, Assign) or not isinstance(node.targets[0], Name) or isinstance(node.value, List):
                continue

            # helper inputs should not be modified since other MRs rely on them
            if hasattr(node, "isHelperInput") and node.isHelperInput == True:
                continue

            # don't consider read-only nodes (except inputs)
            if ir_ast.is_readonly(node) and not ir_ast.is_variable_input(node.targets[0].id, node):
                continue

            # find out if this is a new assignment
            variables, arrays = ir_ast.get_available_vars_before_statement(node)
            if node.targets[0].id in variables:
                continue
            
            relevantNames.append(node.targets[0].id)

        # randomly pick the specified numbers of nodes to mutate
        if len(relevantNames) < number_of_mutations:
            raise MutationNotPossibleException(f"Not enough nodes to mutate. Available nodes: {len(relevantNames)}. Desired number of mutations: {number_of_mutations}")
        names_to_mutate = self.local_random.sample(relevantNames, number_of_mutations)

        # apply transformations to selected nodes
        transformer = self.VectorizationMutationTransformer(names_to_mutate, tree, self.local_random)
        transformer.visit(tree)

        # adjust the state information of all nodes in the tree
        arrays_for_mutated_vars = transformer.nodes_stored
        for ntm in names_to_mutate:

            array_info = arrays_for_mutated_vars[ntm]
            array_name = array_info["array_name"]
            array_idx = array_info["idx"]

            def update_state(n):
                new_state = copy.deepcopy(n.state)

                if not ntm in n.state["variables"]:
                    # we still need to make the array bigger if it is visible
                    if array_name in new_state["arrays"]:
                        # important: we can't be sure at this point if the real helper array field has the value 0 or the value of the replaced variable right now.
                        #            we therefore set it to None so we don't accidentally use it in other mutations where it is important that we know the exact values.
                        new_state["arrays"][array_name]["values"].append(None)
                        new_state["arrays"][array_name]["length"] = array_idx + 1
                        n.state = new_state
                    return
                
                v = new_state["variables"][ntm]["value"]
                # delete entry of variable we moved
                del new_state["variables"][ntm]
              
                # the chosen helper array has now the old variable value in the spot where we stored the variable
                new_state["arrays"][array_info["array_name"]]["values"].append(v)
                new_state["arrays"][array_info["array_name"]]["length"] = array_idx + 1
                
                n.state = new_state

            # adjust states
            # `x` has to be removed from all states
            # the array we moved `x` to has to be updated
            # (made bigger and update the value in all places where `x` was previously visible)
            # note: in places where `x` is not visible *anymore*, the updated array still has the value of `x`!
            #       this means that the `state` may record that the array field is 0 even though it was set to the value of `x`
            for n in ir_ast.walk(tree):
                if hasattr(n, "state"):
                    update_state(n)

        return tree
