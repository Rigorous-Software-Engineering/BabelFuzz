from .ir_to_dsl_interface import IrToDSL, DSLVisitor
from src.global_utils.global_utils import random_string
from ast import *
from src.main_pipeline.intermediate_representation import ir_ast

from src.global_utils import config, global_random

class IrToSilph(IrToDSL):
    class SilphVisitor(DSLVisitor):
        range_used_for_loop_flag = False
        # sometimes we need helper vars. use this counter in the variable names to ensure we don't have the same name twice
        var_counter = 0

        in_arithmetic_expression = 0

        # in case lower-level nodes like BinOps need to extract something to a variable, store these statements here.
        # Higher-level nodes like Assign will print them.
        # This is for example necessary to extract slices if they contain array elements, since Silph cannot currently handle this.
        to_print = []

        def print_aditional_statements(self):
            # if there is something to print beforehand
            if len(self.to_print) != 0:
                for line in self.to_print:
                    self.print_line(line)
                self.to_print = []

        def __init__(self, tree):
            self.tree = tree
            self.to_print = []
            super().__init__()

        def visit_FunctionDef(self, node):
            inputs = ir_ast.get_all_inputs(self.tree)
            params = []
            for party in [0,1]:
                for var_name, var_info in inputs[party].items():
                    # underscores cause errors in silph
                    secrecy = "private" if var_info["isSecret"] else "public"
                    v_name = var_name.replace("_", "")
                    params.append(f"__attribute__(({secrecy}({party}))) int param{v_name}")

            fun_name = node.name
            if fun_name == config.get("MPC_MAIN_FUNCTION_NAME"):
                fun_name = "main"
            self.print_line(f"int {fun_name}({','.join(params)}){{")
            self.print_body(node.body)
            self.print_line("}")

        def visit_Return(self, node):
            checksum_list = node.value
            if not isinstance(checksum_list, List): return
            checksum_elements = [self.visit(el) for el in checksum_list.elts]
            self.print_line(f"return {'+'.join(checksum_elements)};")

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
            self.in_arithmetic_expression += 1
            # get info about the array
            target = self.visit(node.targets[0].value)
            _, available_arrays = ir_ast.get_available_vars_after_statement(node)
            array_info = available_arrays[target]

            list_component = node.value.left if isinstance(node.value.left, List) else node.value.right
            helper_var_name = f"_new_val_{target}_{self.var_counter}"
            self.var_counter += 1

            value = self.visit(list_component.elts[0])

            self.print_aditional_statements()
            self.print_line(f"int {helper_var_name} = {value};")

            self.print_line(f"for (int idx = 0; idx < {array_info['length']}; idx++) {{")
            self.current_indent_level += 1
            self.print_line(f"{target}[idx] = {helper_var_name};")
            self.current_indent_level -= 1
            self.print_line("}")
            self.in_arithmetic_expression -= 1


        def visit_Reassign_Array(self, node):
            # statements of the form `x[idx] = value` (in python)
            target = self.visit(node.targets[0])
            self.in_arithmetic_expression += 1
            value = self.visit(node.value)
            self.in_arithmetic_expression -= 1

            self.print_aditional_statements()
            self.print_line(f"{target} = {value};")

        def visit_Assign_Array(self, node):
            # statements of the form `x = [...]` (in python)
            self.in_arithmetic_expression += 1
            array_name = self.visit(node.targets[0])
            array_list = self.visit(node.value)
            self.in_arithmetic_expression -= 1
            length = len(node.value.elts)

            self.print_aditional_statements()
            self.print_line(f"int {array_name}[{length}] = {{{array_list}}};")

        def visit_Assign_int(self, node):
            target = self.visit(node.targets[0])
            is_input = ir_ast.is_variable_input(node.targets[0].id, node)
            
            # if the variable is not yet available for this line, it is a new variable declaration
            available_variables, available_arrays = ir_ast.get_available_vars_before_statement(node)
            is_new_declaration = node.targets[0].id not in available_variables

            # if this is the declaration of an input, get the value from the parameter
            if is_input and is_new_declaration:
                self.print_aditional_statements()
                self.print_line(f"int {target} = param{target};")
                return

            # otherwise, we need to get the assigned value
            type_prefix = ""
            # we need to prefix declarations with the correct type
            if (is_new_declaration):
                type_prefix = "int "

            self.in_arithmetic_expression += 1
            value = self.visit(node.value)
            self.in_arithmetic_expression -= 1
            self.print_aditional_statements()
            self.print_line(f"{type_prefix}{target} = {value};")

        def visit_Name(self, node):
            # underscores cause problems in silph
            return node.id.replace("_", "")
        
        def visit_Constant(self, node):
            if node.value < 0:
                # silph does not support e.g. `-1`, so we rewrite it as `0-1`
                return f"0{node.value}"
            return str(node.value)

        def visit_Subscript(self, node):
            var_name = self.visit(node.value)
            idx = self.visit(node.slice)

            contains_array_accesses = False
            for n in walk(node.slice):
                if isinstance(n, Subscript):
                    contains_array_accesses = True
                    break

            if contains_array_accesses:
                helper_var_name = f"idx_{self.var_counter}"
                self.var_counter += 1
                self.to_print.append(f"int {helper_var_name} = {idx};")
                return f"{var_name}[{helper_var_name}]"
        
            return f"{var_name}[{idx}]"

        def visit_List(self, node):
            return ', '.join([self.visit(el) for el in node.elts])

        def visit_BinOp(self, node):
            if not isinstance(node.op, Mod):
                return super().visit_BinOp(node)
            
            # special treatment for mod operator to make it equivalent to pythons mod
            # see https://stackoverflow.com/questions/1907565/c-and-python-different-behaviour-of-the-modulo-operation
            self.in_arithmetic_expression += 1
            left = self.visit(node.left)
            right = self.visit(node.right)
            self.in_arithmetic_expression -= 1

            return f"((({left} % {right}) + {right}) % {right})"

        def visit_Compare(self, node):
            comparators = [self.visit(node.left)] + [self.visit(comp) for comp in node.comparators]
            ops = [self.visit(op) for op in node.ops]
            combined = []
            for comp, op in zip(comparators, ops):
                combined.append(comp)
                combined.append(op)
            combined.append(comparators[-1])

            res = "(" + " ".join(combined) + ")"

            if self.in_arithmetic_expression > 0:
                return f"(int){res}"
            return res

        def visit_If(self, node):
            test = self.visit(node.test)
            self.print_aditional_statements()
            self.print_line(f"if ({test}) " + "{")
            self.print_body(node.body)
            self.print_line("}")

            if len(node.orelse) != 0:
                self.print_line("else {")
                self.current_indent_level += 1
                for expr in node.orelse:
                    self.visit(expr)
                self.current_indent_level -= 1
                self.print_line("}")

        def visit_For(self, node):
            iterator = self.visit(node.target)

            # in python, we often use the range function to bound loops.
            # so if we find a range function when visiting node.iter, we want it to return the from/to values
            # instead of returning the representation of the range function call
            self.range_used_for_loop_flag = True
            from_to = self.visit(node.iter)
            self.range_used_for_loop_flag = False

            # other than in python, where we use the range function *before* the loop to get the list we iterate over,
            # we check the loop condition with every iteration.
            # To preserve semantics, we therefore need to extract the loop bound before the loop.
            # Otherwise, the bound may be mutated inside the loop.
            loop_bound = f"loop_bound_{random_string(global_random.r, 6)}"
            self.print_line(f"int {loop_bound} = {from_to['to']};")

            self.print_line(f"for (int {iterator} = {from_to['from']}; {iterator} < {loop_bound}; {iterator}++) " + "{")
            self.print_body(node.body)
            self.print_line("}")

        def visit_Call(self, node):
            # we use `int(x/y)` in the python IR to get the same semantics as integer division in C/EMP. Unwrap the `int`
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

            # silph does not support unary minus
            return f"(0 - {operand})"
            

        def visit_Not(self, node):
            return "!"
        
        def visit_FloorDiv(self, node):
            return "/"
        
        def visit_Break(self, node):
            self.print_line("break;")


    def get_translation(self):
        visitor = self.SilphVisitor(self.tree)
        visitor.visit(self.tree)
        res = visitor.result_code
        return "\n".join(res)
