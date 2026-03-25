from .ir_to_dsl_interface import IrToDSL, DSLVisitor
from ast import *
from src.main_pipeline.intermediate_representation import ir_ast
from .utils import SecrecyVisitor

from src.global_utils import config

class IrToEzPC(IrToDSL):

    int_type = None

    def __init__(self, tree, int_type):
        self.int_type = int_type
        super().__init__(tree)

    class EzPCVisitor(DSLVisitor):
        range_used_for_loop_flag = False
        is_secret_calculation = False
        is_public_calculation = False
        in_guard = False

        int_type = None

        loop_helper_var_counter = 0

        # sometimes we need helper vars. use this counter in the variable names to ensure we don't have the same name twice
        var_counter = 0

        def __init__(self, int_type):
            self.int_type = int_type
            super().__init__()

        def is_variable_secret(self, var_name, node):
            # get variables *after* this line to check if var is secret
            vars_after_line, arrays_after_line = ir_ast.get_available_vars_after_statement(node)
            vars_before_line, arrays_before_line = ir_ast.get_available_vars_before_statement(node)
            
            result = False

            if var_name in vars_after_line:
                result = result or vars_after_line[var_name]["isSecret"]
            if var_name in arrays_after_line:
                result = result or arrays_after_line[var_name]["isSecret"]
            if var_name in vars_before_line:
                result = result or vars_before_line[var_name]["isSecret"]
            if var_name in arrays_before_line:
                result = result or arrays_before_line[var_name]["isSecret"]
            
            return result

        def is_array_secret(self, arr_name, node):
            _, available_arrays = ir_ast.get_available_vars_after_statement(node)
            _, available_arrays_before = ir_ast.get_available_vars_before_statement(node)
            result = False
            if arr_name in available_arrays:
                result = result or available_arrays[arr_name]["isSecret"]
            if arr_name in available_arrays_before:
                result = result or available_arrays_before[arr_name]["isSecret"]
            return result

        def visit_FunctionDef(self, node):
            self.print_line(f"def void main(){{")
            self.print_body(node.body)
            self.print_line("}")

        def visit_Return(self, node):
            checksum_list = node.value
            
            if not isinstance(checksum_list, List):
                return   
            size = len(checksum_list.elts)
            # declare result array             
            self.print_line(f"int32{self.int_type}[{size}] {config.get('CHECKSUM')};")
            # store values in array
            for i, e in enumerate([self.visit(el) for el in checksum_list.elts]):
                self.print_line(f"{config.get('CHECKSUM')}[{i}] = {e};")
            # output array
            self.print_line(f"output(ALL, {config.get('CHECKSUM')});")
            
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
            isSecret = array_info["isSecret"]

            list_component = node.value.left if isinstance(node.value.left, List) else node.value.right
            helper_var_name = f"newval{target}{self.var_counter}"
            self.var_counter += 1

            if isSecret:
                self.is_secret_calculation = True
                value = self.visit(list_component.elts[0])
                self.is_secret_calculation = False
                self.print_line(f"int32{self.int_type} {helper_var_name} = {value};")
            else:
                self.is_public_calculation = True
                value = self.visit(list_component.elts[0])
                self.is_public_calculation = False
                self.print_line(f"int32_pl {helper_var_name} = {value};")

            self.print_line(f"for idx=[0:{array_info['length']}]{{")
            self.current_indent_level += 1
            self.print_line(f"{target}[idx] = {helper_var_name};")
            self.current_indent_level -= 1
            self.print_line("};")

        def visit_Reassign_Array(self, node):
            # statements of the form `x[idx] = value` (in python)
            target = self.visit(node.targets[0].value)
            # indices must always be public values, except when we explicitly want a secret value
            idx = None
            if hasattr(node, "dont_reveal_slice") and node.dont_reveal_slice == True:
                idx = self.visit(node.targets[0].slice)
            else:
                idx = self.visit_slice(node.targets[0].slice)
            value = self.visit(node.value)
            self.print_line(f"{target}[{idx}] = {value};")

        def visit_Assign_Array(self, node):
            # statements of the form `x = [...]` (in python)
            array_name = self.visit(node.targets[0])
            array_name_with_underscores = node.targets[0].id
            is_secret = self.is_array_secret(array_name_with_underscores, node)
            
            # print array declaration
            arr_type = f"int32{self.int_type}" if is_secret else "int32_pl"
            size = len(node.value.elts)
            self.print_line(f"{arr_type}[{size}] {array_name};")
            # store values in array
            for i, e in enumerate([self.visit(el) for el in node.value.elts]):
                self.print_line(f"{array_name}[{i}] = {e};")

        def visit_Assign_int(self, node):
            target = self.visit(node.targets[0])
            target_with_underscores = node.targets[0].id
            is_input = ir_ast.is_variable_input(node.targets[0].id, node)
            is_secret = self.is_variable_secret(target_with_underscores, node)

            # if the variable is not yet available for this line, it is a new variable declaration
            available_variables, available_arrays = ir_ast.get_available_vars_before_statement(node)
            is_new_declaration = node.targets[0].id not in available_variables

            # if this is the declaration of an input
            if is_input and is_new_declaration:
                party = ir_ast.get_party_for_input_variable(target_with_underscores, node)
                if party == config.get("CLIENT_INPUT_ID"):
                    if is_secret:
                        self.print_line(f"input(CLIENT, {target}, int32{self.int_type});")
                    else:
                        self.print_line(f"input(ALL, {target}, int32_pl);")
                elif party == config.get("SERVER_INPUT_ID"):
                    if is_secret:
                        self.print_line(f"input(SERVER, {target}, int32{self.int_type});")
                    else:
                        self.print_line(f"input(ALL, {target}, int32_pl);")
                return

            # otherwise, we need to get the assigned value
            type_prefix = ""
            # we need to prefix declarations with the correct type
            if (is_new_declaration):
                type_prefix = "int32_pl "
                if is_secret:
                    type_prefix = f"int32{self.int_type} "

            value = self.visit(node.value)
            self.print_line(f"{type_prefix}{target} = {value};")

        def visit_BinOp(self, node):
            op = node.op
            op_str = self.visit(op)

            def op_uses_binary_shares(o):
                return type(o) in [BitAnd, BitOr, BitXor, RShift, LShift]

            l_secret, _ = SecrecyVisitor(self.is_variable_secret).check(node.left)
            r_secret, r_contains_variables = SecrecyVisitor(self.is_variable_secret).check(node.right)


            if type(op) == Mult or not (l_secret or r_secret):
                return super().visit_BinOp(node)

            if op_uses_binary_shares(op):
                return super().visit_BinOp(node)

            left = self.visit(node.left)
            right = self.visit(node.right)

            # the compiler sometimes needs type labels when shifts are involved.
            #   examples: `x + (z << y)`, `(z << y) / x`
            # however, the parser does not allow these type labels to be at the beginning of an expression,
            # so we always need to cast the right side.
            #   corrected examples: `x + _al (z << y)`, `(z << y) / _bl x`
            # also, if the op of this node is a multiplication or a shift, we don't need the labels (the compiler would raise an exception otherwise).
            #   example: `(z << y) * x`
            if self.int_type == "_al":
                if isinstance(node.left, BinOp) and op_uses_binary_shares(node.left.op):
                    if r_contains_variables:
                        return f"{left} {op_str} _bl {right}"
                elif isinstance(node.right, BinOp) and op_uses_binary_shares(node.right.op):
                    return f"{left} {op_str} _al {right}"
            else:
                if isinstance(node.left, BinOp) and not op_uses_binary_shares(node.left.op):
                    if r_contains_variables:
                        return f"{left} {op_str} _al {right}"
                elif isinstance(node.right, BinOp) and not op_uses_binary_shares(node.right.op):
                    return f"{left} {op_str} _bl {right}"

            return super().visit_BinOp(node)


        def visit_Name(self, node):
            # no underscores allowed in variable names
            return node.id.replace("_", "")
        
        def visit_Constant(self, node):
            return str(node.value)

        def visit_Subscript(self, node):
            var_name = self.visit(node.value)
            idx = self.visit_slice(node.slice)
            return f"{var_name}[{idx}]"

        def visit_slice(self, node):
            # indices must always be public values
            old_is_secret_calculation = self.is_secret_calculation
            old_is_public_calculation = self.is_public_calculation
            self.is_public_calculation = True
            self.is_secret_calculation = False
            idx = self.visit(node)
            self.is_public_calculation = old_is_public_calculation
            self.is_secret_calculation = old_is_secret_calculation
            return idx

        def visit_List(self, node):
            return ', '.join([self.visit(el) for el in node.elts])

        def visit_Compare(self, node):
            comparators = []
            contains_secret = False

            in_secret_comp = self.is_secret_calculation
            
            # check if this comparison contains (secret) variables
            contains_secret = self.SecrecyVisitor().check_secrecy(node)
            if contains_secret:
                # if yes, make sure constants or public values are cast to secret Integers to make the comparison work
                self.is_secret_calculation = True
            comparators = [self.visit(node.left)] + [self.visit(comp) for comp in node.comparators]
            # avoid flipping the flag if it was set before this whole function was called
            if not in_secret_comp:
                self.is_secret_calculation = False

            ops = [self.visit(op) for op in node.ops]

            combined = []
            for comp, op in zip(comparators, ops):
                combined.append(comp)
                combined.append(op)
            combined.append(comparators[-1])

            result = "(" + " ".join(combined) + ")"
            
            return result

        def visit_If(self, node):
            self.in_guard = True
            self.print_line(f"if ({self.visit(node.test)}) " + "{")
            self.in_guard = False
            self.print_body(node.body)
            if len(node.orelse) == 0:
                self.print_line("};")
            else:
                self.print_line("}")
                self.print_line("else {")
                self.current_indent_level += 1
                for expr in node.orelse:
                    self.visit(expr)
                self.current_indent_level -= 1
                self.print_line("};")

        def visit_For(self, node):
            iterator = self.visit(node.target)

            # in python, we often use the range function to bound loops.
            # so if we find a range function when visiting node.iter, we want it to return the from/to values
            # instead of returning the representation of the range function call
            self.range_used_for_loop_flag = True
            self.is_public_calculation = True
            from_to = self.visit(node.iter)
            self.is_public_calculation = False
            self.range_used_for_loop_flag = False

            # other than in python, where we use the range function *before* the loop to get the list we iterate over,
            # we check the loop condition with every iteration.
            # To preserve semantics, we therefore need to extract the loop bound before the loop.
            # Otherwise, the bound may be mutated inside the loop.
            loop_bound = f"loopbound{self.loop_helper_var_counter}"
            self.loop_helper_var_counter += 1
            self.print_line(f"int32_pl {loop_bound} = {from_to['to']};")

            self.print_line(f"for {iterator} = [{from_to['from']}:{loop_bound}]" + "{")
            self.print_body(node.body)
            self.print_line("};")

        def visit_Call(self, node):
            # we use `int(x/y)` in the python IR to get the same semantics as integer division in C. Unwrap the `int`
            if isinstance(node.func, Name) and node.func.id == "int":
                division = self.visit(node.args[0])
                return f"({division})"
            
            funcName = self.visit(node.func)
            if funcName == "range" and self.range_used_for_loop_flag:
                if len(node.args) == 1:
                    return {"from": "0", "to": self.visit(node.args[0])}
                else:
                    return {"from": self.visit(node.args[0]), "to": self.visit(node.args[1])}

            args = [self.visit(arg) for arg in node.args]
            return f"{funcName}({','.join(args)})"

        def visit_Or(self, node):
            return "||"
        
        def visit_And(self, node):
            return "&&"

        def visit_UnaryOp(self, node):
            op = self.visit(node.op)
            operand = self.visit(node.operand)
            if not isinstance(node.op, USub):
                return f"{op}({operand})"

            # ezpc does not support unary sub
            return f"(0 - {operand})"
        
        def visit_Not(self, node):
            return "!"
        
        def visit_FloorDiv(self, node):
            return "/"

        def visit_Pow(self, node):
            return "^^"
        
        def visit_Break(self, node):
            self.print_line("break;")

        def visit_Continue(self, node):
            self.print_line("continue;")
        
        class SecrecyVisitor(NodeVisitor):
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
                self.visit(node)
                return self.is_secret

    def get_translation(self):
        visitor = self.EzPCVisitor(self.int_type)
        visitor.visit(self.tree)
        res = visitor.result_code
        return "\n".join(res)
