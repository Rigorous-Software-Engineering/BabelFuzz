from ast import *

from src.main_pipeline.intermediate_representation import ir_ast
from .ir_to_dsl_interface import IrToDSL, DSLVisitor
from src.global_utils import config
from .utils import SecrecyVisitor

import random

# to model bitwise operations
helper_fun = """def _bit_op(l, r, op, bitlen):
    result_bits = [getattr(a, op)(b) for a, b in zip(l.bit_decompose(bitlen), r.bit_decompose(bitlen))]
    # bit_compose interprets the bitstring as an unsigned int.
    # we want a signed one. So we shift the result if the sign bit (msb) is 1.
    # (l+r) is a hack to get the right type for bit_compose.
    return (l+r).bit_compose(result_bits) - result_bits[-1] * 2 ** (bitlen)
"""

class IrToMPSPDZ(IrToDSL):
    use_inputs = True
    use_ints = True
    secure_type = None
    clear_type = None
    loop_arg_type = None

    def __init__(self, tree, use_inputs = True, use_ints = True, secure_type = None, clear_type = None, loop_arg_type = None):
        self.use_inputs = use_inputs
        self.use_ints = use_ints
        self.secure_type = secure_type
        self.clear_type = clear_type
        self.loop_arg_type = loop_arg_type
        super().__init__(tree)

    class MPSPDZVisitor(DSLVisitor):
        use_inputs = True
        s_type = "sint"
        c_type = "cint"
        l_type = "cint"

        def __init__(self, use_inputs, use_ints, secure_type, clear_type, loop_arg_type):
            self.use_inputs = use_inputs
            self.use_ints = use_ints
            self.s_type = secure_type
            self.c_type = clear_type
            self.l_type = loop_arg_type
            super().__init__()

        # used to check if variable in an expression are secret, so we know if we need to call ".reveal()"
        # if the expression is used in a context where only public values are allowed (guards, outputs etc.)
        in_guard = False
        in_bool_expression = 0
        
        # stack to keep track if we are in the slice of an ORAM or a normal array
        # e.g. in situations like `o[1 + a[1]]` where o is an ORAM and a is an array
        in_oram_slice = []

        @staticmethod
        def is_dsl(dsl):
            return dsl in config.get("SUPPORTED_DSL")

        def is_variable_secret(self, var_name, node):
            # get variables *after* this line to check if var is secret
            vars_after_line, arrays_after_line = ir_ast.get_available_vars_after_statement(node)
            
            # this can for example happen when function calls are involved in an expression
            if var_name in vars_after_line:
                return vars_after_line[var_name]["isSecret"]

            if var_name in arrays_after_line:
                return arrays_after_line[var_name]["isSecret"]
            
            return False
            
        def visit_Module(self, node):
            self.generic_visit(node)
            # print a call to the main function at the end and print the result
            self.print_line(f"print_ln('{config.get('CHECKSUM')}:%s', {config.get('MPC_MAIN_FUNCTION_NAME')}())")     

        def visit_FunctionDef(self, node):
            self.print_line(f"def {node.name}():")
            self.print_body(node.body)
            
        def visit_Return(self, node):
            checksum_list = node.value
            if not isinstance(checksum_list, List): return
            list_string = self.visit_List_reveal(checksum_list)
            self.print_line(f"return {list_string}")

        def visit_Assign(self, node):
            # if this assignment begins with e.g. `x[0] = ...`, it is an array reassignment
            if isinstance(node.targets[0], Subscript):
                # handle special python syntax to reassign all fields at once (`x[:] = ...`)
                if isinstance(node.targets[0].slice, Slice):
                    return self.visit_Reassign_Whole_Array(node)
                return self.visit_Reassign_Array(node)
            # if the value of the assignment is a list, this is a fresh array assignment
            if isinstance(node.value, List):
                return self.visit_Assign_Array(node)
            ## otherwise this is a normal int assignment
            return self.visit_Assign_int(node)

        def visit_Reassign_Whole_Array(self, node):
            # statements of the form `x[:] = value` (in python)
            # get info about the array
            target = self.visit(node.targets[0].value)
            _, available_arrays = ir_ast.get_available_vars_after_statement(node)
            array_info = available_arrays[target]
            value = self.visit(node.value)
            
            list_component = node.value.left if isinstance(node.value.left, List) else node.value.right
            value = self.visit(list_component.elts[0])
            if array_info["secretIndices"]:
                # ORAM doesn't have the assign_all function, so we have to do it via a loop
                self.print_line(f"_new_val_{target} = {value}")
                self.print_line(f"for idx in range({array_info['length']}):")
                self.current_indent_level += 1
                self.print_line(f"{target}[idx] = _new_val_{target}")
                self.current_indent_level -= 1
            else:
                # if this is a normal array, use the assign_all helper function to update the whole array
                self.print_line(f"{target}.assign_all({value})")

        def visit_Reassign_Array(self, node):
            # statements of the form `x[idx] = value` (in python)
            value = self.visit(node.value)
            target = self.visit(node.targets[0])
            self.print_line(f"{target} = {value}")

        def visit_Assign_Array(self, node):
            # statements of the form `x = [...]` (in python)
            array_name = self.visit(node.targets[0])
            _, available_arrays = ir_ast.get_available_vars_after_statement(node)
            array_info = available_arrays[array_name]
            is_secret = array_info["isSecret"]
            is_oram = array_info["secretIndices"]
            array_list = None
            constructor = self.s_type if is_secret else self.c_type
            
            if is_secret and self.is_dsl("mpspdz-binary"):
                # in binary mode, the compiler throws an error if a secret list is initialized with non-secret values
                array_list = self.visit_List_secret(node.value)
            else:
                array_list = self.visit(node.value)

            # binary mode compiler can't handle empty arrays
            if len(node.value.elts) == 0 and self.is_dsl("mpspdz-binary"):
                if is_oram:
                    self.print_line(f"{array_name} = OptimalORAM(1, {self.s_type})")
                else:
                    self.print_line(f"{array_name} = {constructor}.Array(1)")
                return

            if is_oram:
                # print array declaration
                length = len(node.value.elts)
                self.print_line(f"{array_name} = OptimalORAM({length}, {self.s_type})")

                # print assignments
                list_name = "list_" + array_name
                self.print_line(f"{list_name} = {array_list}")
                self.print_line(f"for idx, element in enumerate({list_name}):")
                self.current_indent_level += 1
                self.print_line(f"{array_name}[idx] = element")
                self.current_indent_level -= 1
            else:
                # print array declaration
                length = len(node.value.elts)
                self.print_line(f"{array_name} = {constructor}.Array({length})")

                # print assignment
                self.print_line(f"{array_name}.assign({array_list})")

        def visit_Assign_int(self, node):
            # statements of the form `x = value` (in python)
            target = self.visit(node.targets[0])
            vars_for_line, _ = ir_ast.get_available_vars_before_statement(node)
            is_new_declaration = target not in vars_for_line
            is_input = ir_ast.is_variable_input(target, node)
            is_secret = self.is_variable_secret(target, node)

            # if this is an input and a new declaration, call the MP-SPDZ input function
            if is_new_declaration and is_input:
                if self.use_inputs:
                    # get player that inputs this
                    party = ir_ast.get_party_for_input_variable(target, node)
                    # if this is a public input, reveal the secret (there is no public input function)
                    reveal = "" if is_secret else ".reveal()"
                    # in binary mode we have to additionally cast public inputs to regint
                    wrapper = self.c_type if self.is_dsl("mpspdz-binary") and not is_secret else ""
                    self.print_line(f"{target} = {wrapper}({self.s_type}.get_input_from({party}){reveal})")
                else:
                    input_type = self.s_type if is_secret else self.c_type
                    self.print_line(f"{target} = {input_type}({self.visit(node.value)})")
                return

            # else, treat this as a usual variable
            value = self.visit(node.value)
            type_constructor = self.s_type if is_secret else self.c_type

            # if this variable is already available, this is a reassignment
            # in MP-SPDZ, we need to call update to reassign
            if not is_new_declaration:
                # if we translate for integer programs, we don't have to add an extra constructor.
                # for fixed point programs, we have to wrap constants in an extra constructor.
                # we also do that for non-constants since in edge cases (like `x.update(lc)`, where `lc` is a loop counter and therefore a regint), we need a constructor
                if self.use_ints:
                    self.print_line(f"{target}.update({value})")
                else:
                    self.print_line(f"{target}.update({type_constructor}({value}))")
                return
            
            # otherwise, this is a new assignment            
            self.print_line(f"{target} = {type_constructor}({value})")

        def visit_Subscript(self, node):
            var_name = self.visit(node.value)
            self.in_oram_slice.append(False)
            idx = self.visit(node.slice)
            self.in_oram_slice.pop()
            is_s, contains_vars = SecrecyVisitor(self.is_variable_secret).check(node.slice)
            if not self.use_ints and contains_vars:
                type_constr = "sint" if is_s else "cint"
                return f"{var_name}[{type_constr}({idx})]"
    
            return f"{var_name}[{idx}]"
        
        def visit_Subscript_Reveal(self, node):
            var_name = self.visit(node.value)
            res = self.visit_Subscript(node)
            if self.is_variable_secret(var_name, node):
                return f"{res}.reveal()"
            return res

        def visit_List(self, node):
            return f"[{', '.join([self.visit(el) for el in node.elts])}]"
        
        def visit_List_reveal(self, node):
            """returns the list as a string, with every secret element revealed"""
            return f"[{', '.join([self.visit_Name_Reveal(el) if isinstance(el, Name) else self.visit_Subscript_Reveal(el) for el in node.elts])}]"

        def visit_List_secret(self, node):
            """returns the list as a string, with every element cast to the secret type"""
            return f"[{', '.join([f'{self.s_type}({self.visit(el)})' for el in node.elts])}]"
        
        def visit_Constant(self, node):
            con = super().visit_Constant(node)
            if len(self.in_oram_slice) > 0 and self.in_oram_slice[-1]:
                con = f"{self.s_type}({con})"
            return con

        def visit_Name_Reveal(self, node):
            """return the name with a `.reveal()` appended if the variable is secret"""
            if self.is_variable_secret(node.id, node):
                return f"{node.id}.reveal()"
            return node.id

        def visit_If(self, node):
            # when visiting the guard, check if there is a secret variable involved
            # if yes, reaveal the guard (since MP-SPDZ does not allow secret guards)
            self.in_guard = True
            guard_expression = self.visit(node.test)
            self.in_guard = False

            if_annotation = "@if_"
            if len(node.orelse) != 0:
                if_annotation = "@if_e"

            self.print_line(f"{if_annotation}({guard_expression})")
            self.print_line("def _():")
            self.print_body(node.body)

            if len(node.orelse) != 0:
                self.print_line("@else_")
                self.print_line("def _():")
                self.current_indent_level += 1
                for expr in node.orelse:
                    self.visit(expr)
                self.current_indent_level -= 1

        def is_negative_constant(self, node):
            # either the negative number is wrapped in an unary operation or is is just a negative number as the value of a Constant
            unary_op_negated = isinstance(node, UnaryOp) and isinstance(node.op, USub) and isinstance(node.operand, Constant) and node.operand.value > 0
            negative_constant = isinstance(node, Constant) and node.value < 0
            return unary_op_negated or negative_constant

        def visit_For(self, node):
            iterator = self.visit(node.target)

            annotation = "for_range_opt"

            # use for_range if there is a break in the loop. Compiler crashes otherwise
            if self.BreakVisitor().check(node):
                annotation = "for_range"
            elif hasattr(node, "rand"):
                # decide if we want to use "for_range" or "for_range_opt"
                # use the random seed stored in the node for that decision (generated in codegen)
                node_rand = random.Random(node.rand)
                if node_rand.random() < 0.5:
                    annotation = "for_range"

            # this is most likely a call to the range function.
            # In this case, we have to check if the argument of range is a secret variable.
            # If yes, we have to extract and reveal it.
            # Otherwise, MP-SPDZ throws an (expected) compile error.
            # example:
            #   `for i in range(x)`
            # becomes
            #   `arg_x = x.reveal()`
            #   `for i in range(arg_x)`
            range_fun = node.iter
            if isinstance(range_fun, Call) and isinstance(range_fun.func, Name) and range_fun.func.id == "range":
                arg = range_fun.args[0]
                arg_name = self.visit(arg)
                if isinstance(arg, Name) and self.is_variable_secret(arg.id, node):
                    revealed_arg_name = self.visit_Name_Reveal(arg)
                    # extract var
                    arg_name = f"arg_{arg.id}"
                    self.print_line(f"{arg_name} = {self.l_type}({revealed_arg_name})")
                if isinstance(arg, Subscript) and self.is_variable_secret(arg.value.id, node):
                    # if this is a field of an array
                    revealed_arg_name = self.visit_Subscript_Reveal(arg)
                    arg_name = f"arg_{arg.value.id}"
                    self.print_line(f"{arg_name} = {self.l_type}({revealed_arg_name})")

                if not self.use_ints:
                    # if we use fixed point computations, we have to cast the loop bound to int 
                    self.print_line(f"@{annotation}(cint({arg_name}))")
                elif self.is_negative_constant(arg):
                    # in case we have e.g. `for i in range(-1)`, we can't use `@for_range_opt` as is, since it does not allow negative args.
                    # We wrap the negative constant in a runtime value to mitigate this problem.
                    self.print_line(f"@{annotation}({self.c_type}({arg_name}))")
                else:
                    self.print_line(f"@{annotation}({arg_name})")
                self.print_line(f"def _({iterator}):")
                self.print_body(node.body)
                return

            # else, just visit everything as usual
            # note: this should not happen, as all loops should be done using range
            self.print_line(f"for {iterator} in {self.visit(node.iter)}:")
            self.print_body(node.body)

        def visit_Call(self, node):
            funcName = self.visit(node.func)
            args = [self.visit(arg) for arg in node.args]            
            return f"{funcName}({','.join(args)})"

        def visit_BinOp(self, node):
            op = node.op
            # get left and right side and check which one of them is secret
            left = self.visit(node.left)
            l_secret, l_contains_variables = SecrecyVisitor(self.is_variable_secret).check(node.left)
            right = self.visit(node.right)
            r_secret, r_contains_variables = SecrecyVisitor(self.is_variable_secret).check(node.right)
            
            if type(op) not in [BitAnd, BitOr, BitXor, FloorDiv, Mod, Pow]:
                # we need a special translation in the fixed point mode
                if self.is_dsl("mpspdz-field-fixed"):
                    # if one side of the expression is a cfix (normal binop without secrets) and the other is a sfixbit (comparison with secrets), we need to cast.
                    # otherwise the compiler throws an error.
                    if (l_secret and isinstance(node.left, Compare)) ^ (r_secret and isinstance(node.right, Compare)):
                        # cast the secret side from sfixbit to sfix
                        if l_secret:
                            left = f"sfix({left})"
                        else:
                            right = f"sfix({right})"
                        return f"({left} {self.visit(op)} {right})"

                return super().visit_BinOp(node)

            # we need to wrap the left operand in a cint/cfix if it is a constant. MP-SPDZ throws an error otherwise
            if type(op) == Pow:
                # wrap left operand in (possibly redundant) constructor.
                # reason: if we have `secret_value * 0`, l_secret will be set to True, but MP-SPDZ will treat it as an int (since we know it's 0).
                le = f"{self.s_type}({left})" if l_secret else f"{self.c_type}({left})"
                return f"({le} ** {right})"
        
            if type(op) in [BitAnd, BitOr, BitXor]:
                op_fun = ""
                if type(op) == BitAnd: op_fun = "bit_and"
                elif type(op) == BitOr: op_fun = "bit_or"
                elif type(op) == BitXor: op_fun = "bit_xor"
                # wrap in additional constructors
                # reason: if we have `secret_value * 0`, l_secret will be set to True, but MP-SPDZ will treat it as an int (since we know it's 0).
                # same with cint/cfix
                le = f"{self.s_type}({left})" if l_secret else f"{self.c_type}({left})"
                ri = f"{self.s_type}({right})" if r_secret else f"{self.c_type}({right})"
                return f"_bit_op({le}, {ri}, '{op_fun}', {config.get('BIT_LENGTH', 16)})"
            
            if not r_contains_variables:
                right = f"{self.c_type}({right})"
            
            if not l_contains_variables:
                left = f"{self.c_type}({left})"
            
            if type(op) == FloorDiv:
                if r_secret:
                    return f"{self.s_type}({left}).int_div(({right}), {config.get('BIT_LENGTH', 16)})"
                if l_secret:
                    return f"({left}).int_div({self.s_type}({right}), {config.get('BIT_LENGTH', 16)})"
                return f"(({left}) // ({right}))"
            
            if type(op) == Mod:
                if l_secret or r_secret:
                    return f"{self.s_type}({left}).int_mod(({right}), {config.get('BIT_LENGTH', 16)})"
                return f"(({left}) % ({right}))"

            # generic visit of binops
            return super().visit_BinOp(node)

        def visit_BoolOp(self, node):
            self.in_bool_expression += 1
            op = self.visit(node.op)
            operands = []
            is_secret, _ = SecrecyVisitor(self.is_variable_secret).check(node)
            for idx, o in enumerate(node.values):
                operand = self.visit(o)
                # problem in binary setting: runtime throws an error when we use boolean operations on plain values
                # we therefoer cast one of them to the secret type
                if self.is_dsl("mpspdz-binary") and not is_secret and idx == 0:
                    operand = f"{self.s_type}({operand})"
                    is_secret = True
                operands.append(operand)
            self.in_bool_expression -= 1

            # we only reveal the whole boolean expression in binary mode
            if self.is_dsl("mpspdz-binary") and is_secret and self.in_guard:
                return "(" + op.join(operands) + ").reveal()"
            return "(" + op.join(operands) + ")"

        def visit_Compare(self, node):
            comparators = []
            contains_secret = False
            contains_variables = False
            
            # check if this comparison contains (secret) variables
            contains_secret, contains_variables = SecrecyVisitor(self.is_variable_secret).check(node)
        
            comparators = [self.visit(node.left)] + [self.visit(comp) for comp in node.comparators]
            ops = [self.visit(op) for op in node.ops]

            combined = []
            for comp, op in zip(comparators, ops):
                combined.append(comp)
                combined.append(op)
            combined.append(comparators[-1])

            result = ""

            # if the comparison only contains constants, the comparison will evaluate to a bool.
            # In this case, cast the result of the comparison to a regular integer.
            # Otherwise, we can't use `&`/`|` with other comparisons that do contain variables (since those evaluate to a regint)
            if not contains_variables:
                result += "regint"

            result += "(" + " ".join(combined) + ")"

            # reveal the result of the comparison if there are secrets involved, and
            # - we are not in a bool expression (such as `(x > y) and (x > z)`) because in this case the whole expression is revealed at the end
            # - OR we are not in binary mode (in binary mode, whole bool expressions get revealed, while in other modes the comparisons themselves are revealed)
            if self.in_guard and contains_secret and (self.in_bool_expression == 0 or not self.is_dsl("mpspdz-binary")):
                result += ".reveal()"
            
            return result

        def visit_Or(self, node):
            return "|"
        
        def visit_And(self, node):
            return "&"

        def visit_UnaryOp(self, node):
            op = self.visit(node.op)
            operand = self.visit(node.operand)
            return f"({op} ({operand}))"

        def visit_Not(self, node):
            # we only have and, or and xor. See https://mp-spdz.readthedocs.io/en/latest/Compiler.html?highlight=unary#Compiler.types.sintbit
            return "1 ^"

        def visit_Break(self, node):
            self.print_line("break_loop()")
            
        
        class BreakVisitor(NodeVisitor):
            """
            Used to check if a loop contains a break.
            """
            def __init__(self):
                self.contains_break = False

            def visit_Break(self, node):
                self.contains_break = True
           
            def check(self, node):
                self.contains_break = False
                self.visit(node)
                return self.contains_break


    def get_translation(self):
        visitor = self.MPSPDZVisitor(self.use_inputs, self.use_ints, self.secure_type, self.clear_type, self.loop_arg_type)
        visitor.visit(self.tree)
        res = visitor.result_code
        imports = ["from Compiler.oram import OptimalORAM"]
        return "\n".join(imports) + "\n" + helper_fun + "\n" + "\n".join(res)
        