from .ir_to_dsl_interface import IrToDSL, DSLVisitor
from ast import *
from src.main_pipeline.intermediate_representation import ir_ast

from src.global_utils import config

prefixes = """
#include "emp-sh2pc/emp-sh2pc.h"
using namespace emp;
using namespace std;

"""

main_function= """
int main(int argc, char** argv) {
    int bitsize, port, party;
    bitsize = atoi(argv[3]);
    char fname_a[40] = "data/P1";
    char fname_b[40] = "data/P0";

    ifstream infile_a(fname_a);
    ifstream infile_b(fname_b);

    string inputs_a[<INPUTS_A>];
    string inputs_b[<INPUTS_B>];

    if(infile_a.is_open()) {
        for( int i=0; i<<INPUTS_A>; i++) {
            getline( infile_a, inputs_a[i]);
        }
        infile_a.close();
    }

    if(infile_b.is_open()) {
        for( int i=0; i<<INPUTS_B>; i++) {
            getline( infile_b, inputs_b[i]);
        }
        infile_b.close();
    }
    parse_party_and_port(argv, &party, &port);
    NetIO * io = new NetIO(party==ALICE ? nullptr : "127.0.0.1", port);
    setup_semi_honest(io, party);
    mpc_main(bitsize, inputs_a, inputs_b);
    delete io;
}
"""

# main function includes parsing of input files. Therefore, the size of the inputs has to be known.
def get_main(inputs_num_a, inputs_num_b):
    return main_function.replace("<INPUTS_A>", str(inputs_num_a)).replace("<INPUTS_B>", str(inputs_num_b))

class IrToEMP(IrToDSL):
    class EMPVisitor(DSLVisitor):
        range_used_for_loop_flag = False
        is_secret_calculation = False
        is_public_calculation = False
        in_guard = False

        input_counter_a = 0
        input_counter_b = 0
        loop_bound_counter = 0

        # sometimes we need helper vars. use this counter in the variable names to ensure we don't have the same name twice
        var_counter = 0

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
            self.print_line(f"void {node.name}(int bitsize, string inputs_a[], string inputs_b[]){{")
            self.print_body(node.body)
            self.print_line("}")

        def visit_Return(self, node):
            checksum_list = node.value
            
            if not isinstance(checksum_list, List):
                self.print_line(f"return;")
                return                
            self.is_public_calculation = True
            checksum_list_string = self.visit(checksum_list)
            # list_elements = [self.visit(el) for el in checksum_list.elts]
            # # reveal secret variables
            # list_elements = [f"{el}.reveal<int>()" if self.is_variable_secret(el, node) else el for el in list_elements]
            self.print_line(f"int {config.get('CHECKSUM')}[] = {{{checksum_list_string}}};")
            # print array
            self.print_line(f"cout << \"{config.get('CHECKSUM')}:[\";")
            self.print_line(f"int size = int(sizeof({config.get('CHECKSUM')})/sizeof(*{config.get('CHECKSUM')}));")
            self.print_line(f"for (int i = 0; i < size; i++)  {{")
            self.print_line(f"    cout << {config.get('CHECKSUM')}[i];")
            self.print_line(f"    if (i !=  size-1) cout << \", \";")
            self.print_line(f"}}")
            self.print_line(f"cout << ']' << endl;")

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
            helper_var_name = f"_new_val_{target}_{self.var_counter}"
            self.var_counter += 1

            if isSecret:
                self.is_secret_calculation = True
                value = self.visit(list_component.elts[0])
                self.is_secret_calculation = False
                self.print_line(f"Integer {helper_var_name} = {value};")
            else:
                self.is_public_calculation = True
                value = self.visit(list_component.elts[0])
                self.is_public_calculation = False
                self.print_line(f"int {helper_var_name} = {value};")

            self.print_line(f"for (int idx = 0; idx < {array_info['length']}; idx++) {{")
            self.current_indent_level += 1
            self.print_line(f"{target}[idx] = {helper_var_name};")
            self.current_indent_level -= 1
            self.print_line("}")

        def visit_Reassign_Array(self, node):
            # statements of the form `x[idx] = value` (in python)
            target = self.visit(node.targets[0].value)

            # indices must always be public values, except when we explicitly want a secret value
            idx = None
            if hasattr(node, "dont_reveal_slice") and node.dont_reveal_slice == True:
                idx = self.visit(node.targets[0].slice)
            else:
                idx = self.visit_slice(node.targets[0].slice)
            
            value = None

            # if the secrecy of the value and the array do not match,
            # we either have to cast to a secret Integer or call reveal to get a public int
            if self.is_array_secret(target, node):
                self.is_secret_calculation = True
                value = self.visit(node.value)
                self.is_secret_calculation = False
            else:
                self.is_public_calculation = True
                value = self.visit(node.value)
                self.is_public_calculation = False

            self.print_line(f"{target}[{idx}] = {value};")

        def visit_Assign_Array(self, node):
            # statements of the form `x = [...]` (in python)
            array_name = self.visit(node.targets[0])
            is_secret = self.is_array_secret(array_name, node)
            
            # print array declaration
            arr_type = "Integer" if is_secret else "int"
            array_list = None
            if is_secret:
                self.is_secret_calculation = True
                array_list = self.visit(node.value)
                self.is_secret_calculation = False
            else:
                self.is_public_calculation = True
                array_list = self.visit(node.value)
                self.is_public_calculation = False
            self.print_line(f"{arr_type} {array_name}[] = {{{array_list}}};")


        def visit_Assign_int(self, node):
            target = self.visit(node.targets[0])
            is_input = ir_ast.is_variable_input(node.targets[0].id, node)
            is_secret = self.is_variable_secret(target, node)

            # if the variable is not yet available for this line, it is a new variable declaration
            available_variables, available_arrays = ir_ast.get_available_vars_before_statement(node)
            is_new_declaration = node.targets[0].id not in available_variables

            # if this is the declaration of an input, get the value from the parameter
            if is_input and is_new_declaration:
                party = ir_ast.get_party_for_input_variable(target, node)
                if party == config.get("CLIENT_INPUT_ID"):
                    # bitsize is an argument of the mpc_main function
                    if is_secret:
                        self.print_line(f"Integer {target}(bitsize, stoi(inputs_a[{self.input_counter_a}]), ALICE);")
                    else:
                        self.print_line(f"int {target} = stoi(inputs_a[{self.input_counter_a}]);")
                    self.input_counter_a += 1
                elif party == config.get("SERVER_INPUT_ID"):
                    # bitsize is an argument of the mpc_main function
                    if is_secret:
                        self.print_line(f"Integer {target}(bitsize, stoi(inputs_b[{self.input_counter_b}]), BOB);")
                    else:
                        self.print_line(f"int {target} = stoi(inputs_b[{self.input_counter_b}]);")
                    self.input_counter_b += 1
                return

            # otherwise, we need to get the assigned value
            type_prefix = ""
            # we need to prefix declarations with the correct type
            if (is_new_declaration):
                type_prefix = "int "
                if is_secret:
                    type_prefix = "Integer "

            # if we assign a secret variable, we have to cast all public values to secret Integers to make the calculation work.
            # otherwise, we need to reveal secrets.
            if is_secret:
                self.is_secret_calculation = True
            else:
                self.is_public_calculation = True
            value = self.visit(node.value)
            self.is_secret_calculation = False
            self.is_public_calculation = False
            self.print_line(f"{type_prefix}{target} = {value};")

        def visit_Name(self, node):
            result = node.id
            is_secret = self.is_variable_secret(result, node)
            if self.is_public_calculation and is_secret:
                return f"{result}.reveal<int>()"
            if self.is_secret_calculation and not is_secret:
                # bitsize is an argument of the mpc_main function
                return f"Integer(bitsize, {result})"
            return result
        
        def visit_Constant(self, node):
            val = node.value
            if self.is_secret_calculation:
                # bitsize is an argument of the mpc_main function
                return f"Integer(bitsize, {val})"
            return str(val)

        def visit_Subscript(self, node):
            var_name = node.value.id
            idx = self.visit_slice(node.slice)
            is_secret = self.is_array_secret(var_name, node)

            if self.is_public_calculation and is_secret:
                return f"{var_name}[{idx}].reveal<int>()"
            if self.is_secret_calculation and not is_secret:
                # bitsize is an argument of the mpc_main function
                return f"Integer(bitsize, {var_name}[{idx}])"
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

        def visit_BinOp(self, node):
            if not isinstance(node.op, Mod):
                return super().visit_BinOp(node)
            
            # special treatment for mod operator to make it equivalent to pythons mod
            # see https://stackoverflow.com/questions/1907565/c-and-python-different-behaviour-of-the-modulo-operation
            left = self.visit(node.left)
            right = self.visit(node.right)
            return f"((({left} % {right}) + {right}) % {right})"

        def visit_Compare(self, node):
            comparators = []
            contains_secret = False

            # we can use comparisons in arithmetic calculations.
            # in EMP, we have to cast a lot to make this work.
            # this flag records if we are already in a secret calculation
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

            # reveal the result of the comparison if there are secrets involved
            if contains_secret:
                result += ".reveal<bool>()"
            
            # if we are in a bin op or in an assignment, we are using this boolean as an integer.
            # If this is the case, we have to cast the secret Bit to bool (using reveal) in order to cast the whole thing to Integer
            if in_secret_comp and (ir_ast.get_parent_of_type(node, BinOp) != None or ir_ast.get_parent_of_type(node, Assign) != None):
                # avoid calling reveal twice
                if not contains_secret:
                    result += ".reveal<bool>()"
                result = f"Integer(bitsize, {result})"
            
            return result

        def visit_If(self, node):
            self.in_guard = True
            self.print_line(f"if ({self.visit(node.test)}) " + "{")
            self.in_guard = False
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
            self.is_public_calculation = True
            from_to = self.visit(node.iter)
            self.is_public_calculation = False
            self.range_used_for_loop_flag = False

            # other than in python, where we use the range function *before* the loop to get the list we iterate over,
            # we check the loop condition with every iteration.
            # To preserve semantics, wee therefore need to extract the loop bound before the loop.
            # Otherwise, the bound may be mutated inside the loop.
            loop_bound = f"loop_bound_{self.loop_bound_counter}"
            self.loop_bound_counter += 1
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
            return f"{op}({operand})"

        def visit_Not(self, node):
            return "!"
        
        def visit_FloorDiv(self, node):
            return "/"
        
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
        visitor = self.EMPVisitor()
        visitor.visit(self.tree)
        res = visitor.result_code
        mpc_main_function = "\n".join(res)

        # we need the number of inputs for each party for the actual main function,
        # since it parses the input files
        inputs = ir_ast.get_all_inputs(self.tree)
        inputs_num_a = len(inputs[1].keys())
        inputs_num_b = len(inputs[0].keys())
        main_function = get_main(inputs_num_a, inputs_num_b)
        return prefixes + mpc_main_function + main_function
