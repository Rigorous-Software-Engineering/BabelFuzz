import ast
import copy

from src.global_utils import config
from .BoundedInt import bint, ValueOutOfRangeError

class BoundInstrumenter(ast.NodeTransformer):
    """Adds typing and asserts to the code to avoid over/underflows and to ensure loops don't have too many iterations."""
    get_value = False
    
    def get_bint_wrapper(self, value):
        """returns a node that evaluates to `bint(value)`"""
        if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) and value.func == "bint":
            return value
        return ast.Call(
            func=ast.Name(id="bint", ctx=ast.Load()),
            args=[value],
            keywords=[]
        )

    def get_value_wrapper(self, value):
        """returns a node that evaluates to `bint(value).value`"""
        # if `value` is already wrapped, do nothing
        if isinstance(value, ast.Attribute) and isinstance(value.value, ast.Call) and isinstance(value.value.func, ast.Name) and value.value.func.id == "bint" and value.attr == "value":
            return value
        return ast.Attribute(
            value=self.get_bint_wrapper(value),
            attr="value",
            ctx=ast.Load()
        )

    @staticmethod
    def get_assert_lt_max_loop_iters(variable):
        """returns a node that evaluates to `assert(<variable> <= max_loop_iterations)`"""
        return ast.Assert(
            test=ast.Compare(
                left=variable,
                ops=[ast.LtE()],
                comparators=[ast.Constant(config.get("MAX_LOOP_ITERATIONS"))]
            )
        )
    
    @staticmethod
    def get_assert_gte_0_wrapper(expression):
        """returns a node that evaluates to `assert(<expression> >= 0)`"""
        return ast.Assert(
            test=ast.Compare(
                left=expression,
                ops=[ast.GtE()],
                comparators=[ast.Constant(0)]
            )
        )
    @staticmethod
    def get_assert_lt_len_wrapper(expression, array):
        """returns a node that evaluates to `assert(<expression> < len(<array>))`"""
        return ast.Assert(
            test=ast.Compare(
                left=expression,
                ops=[ast.Lt()],
                comparators=[ast.Call(
                    func=ast.Name(id='len', ctx=ast.Load()),
                    args=[ast.Name(id=array, ctx=ast.Load())],
                    keywords=[]
                )]
            )
        )
    
    @staticmethod
    def get_assert_lt_bitlength(expression):
        """returns a node that evaluates to `assert(<expression> < <bitlength>)`"""
        return ast.Assert(
            test=ast.Compare(
                left=expression,
                ops=[ast.Lt()],
                comparators=[ast.Constant(config.get("BIT_LENGTH"))]
            )
        )
    
    def get_assert_nodes_for_arrays(self, array_slice, array_name):
        # no asserts for statements like `x[:]`
        if isinstance(array_slice, ast.Slice):
            return []
        sl = self.visit(array_slice)
        return [
            self.get_assert_gte_0_wrapper(sl),
            self.get_assert_lt_len_wrapper(sl, array_name)
        ]

    
    def visit_BinOp(self, node):
        """
        Wraps each binary operation in a bint to make sure there are no over/underflows in intermediate values.
        E.g. in `x = (max_val + 42) - (max_val + 42)`
        If we would only do `x = bint((max_val + 42) - (max_val + 42))`, this overflow would not be caught.
        """
        self.generic_visit(node)
        # dont wrap list constructors like e.g. `[42] * 10`
        if isinstance(node.left, ast.List) or isinstance(node.right, ast.List):
            return node
        if self.get_value:
            return self.get_value_wrapper(node)
        return self.get_bint_wrapper(node)

    def visit_Assign(self, node):
        new_node = None
        if isinstance(node.value, ast.List):
            new_node = ast.Assign(
                targets=[self.visit(node.targets[0])],
                # value=ast.List(elts=[self.get_bint_wrapper(self.visit(v)) for v in node.value.elts]),
                value=self.visit(node.value),
            )
        else:
            new_node = ast.Assign(
                targets=[self.visit(node.targets[0])],
                value=self.visit(node.value),
            )

        # assert that slices are not negative and do not exceed array bounds.
        # in python, this would mean we count from the end of the list. But MPC DSLs do not support this.
        # we also check that we don't shift by more than the bitlength - 1.
        assert_nodes = []
        target = node.targets[0]
        if isinstance(target, ast.Subscript):
            assert_nodes += self.get_assert_nodes_for_arrays(target.slice, target.value.id)
        for n in ast.walk(node.value):
            if isinstance(n, ast.Subscript):
                assert_nodes += self.get_assert_nodes_for_arrays(n.slice, n.value.id)
            if isinstance(n, ast.BinOp) and isinstance(n.op, (ast.RShift, ast.LShift)):
                assert_nodes.append(self.get_assert_lt_bitlength(n.right))


        ast.copy_location(new_node, node)
        ast.fix_missing_locations(new_node)
        return assert_nodes + [new_node]

    def visit_Name(self, node):
        if node.id == "bint":
            return node
        if self.get_value:
            return self.get_value_wrapper(node)
        return node

    def visit_Subscript(self, node):
        new_node = ast.Subscript(
            value = node.value,
            slice=None
        )

        if isinstance(node.slice, ast.Constant):
            new_node.slice = node.slice

        # make sure the indices are not wrapped in bints
        # since there can be nested BinOps in the slice, only change the get_value flag if it is currently false
        if not self.get_value:
            self.get_value = True
        new_node.slice = node.slice
        # don't wrap the slice for statements like `x[:]`
        if not isinstance(node.slice, ast.Slice):
            new_node.slice = self.get_value_wrapper(self.visit(node.slice))
        self.get_value = False

        ast.copy_location(new_node, node)
        ast.fix_missing_locations(new_node)
        return new_node
    
    def visit_If(self, node):
        self.generic_visit(node)
        # make sure array indices stay in bounds
        assert_nodes = []
        for n in ast.walk(node.test):
            if isinstance(n, ast.Subscript):
                assert_nodes += self.get_assert_nodes_for_arrays(n.slice, n.value.id)
        return assert_nodes + [node]

    def visit_Call(self, node):
        """
        when we use variables (which will be of type bint) as arguments for the range function,
        extract their values first.
        """
        if isinstance(node.func, ast.Name) and (node.func.id == "range" or node.func.id == "int"):
            new_args = []
            for arg in node.args:
                new_args.append(self.get_value_wrapper(arg))
            node.args = new_args
        self.generic_visit(node)
        ast.fix_missing_locations(node)
        return node

    def visit_For(self, node):
        """
        For every loop, insert an assertion that limits the number of iterations.
        Executing the code will then throw AssertionErrors, which signal that the loop should be re-generated.
        """
        self.generic_visit(node)
        assert_nodes = []
        guard = node.iter
        if isinstance(guard, ast.Call) and isinstance(guard.func, ast.Name) and guard.func.id == "range":
            if len(guard.args) == 1:
                arg = guard.args[0]
                assert_nodes.append(self.get_assert_lt_max_loop_iters(arg))

                # when using fixed point computation with MP-SPDZ, we can't have negative loop iterations because necessary casting does not work
                if "mpspdz-field-fixed" in config.get("SUPPORTED_DSL"):
                    assert_nodes.append(self.get_assert_gte_0_wrapper(arg))
        
        for n in ast.walk(node.iter):
            if isinstance(n, ast.Subscript):
                assert_nodes += self.get_assert_nodes_for_arrays(n.slice, n.value.id)

        if len(assert_nodes) != 0:
            for n in assert_nodes:
                ast.fix_missing_locations(n)
            ast.fix_missing_locations(node)
            return assert_nodes + [node]
        return node

def get_checksum(module):
    """
    Executes the given code and returns the checksum
    """
    variables = {}
    tree = copy.deepcopy(module)

    # append `CHECKSUM = mpc_main()`
    tree.body.append(
        ast.Assign(
            targets=[ast.Name(id=config.get("CHECKSUM"), ctx=ast.Store())],
            value = ast.Call(
                func=ast.Name(id=config.get("MPC_MAIN_FUNCTION_NAME"), ctx=ast.Load()),
                args=[],
                keywords=[],
            )
        )
    )
    ast.fix_missing_locations(tree)
    exec(ast.unparse(tree), {}, variables)
    checksum = variables[config.get("CHECKSUM")]
    # sometimes we use comparison operators in arithmetic expressions.
    # cast everything to integers to avoid "True" or "False" in the checksum.
    if isinstance(checksum, list):
        checksum = [int(v) for v in checksum]
    return checksum

def wrap_in_bints(variables, arrays):
    result = {}
    for var in variables:
        result[var] = bint(variables[var]['value'])

    for array in arrays:
        result[array] = [bint(v) for v in arrays[array]["values"]]
    
    return result

def execute_code(variables, arrays, node):
    """
    Executes the code resulting from unparsing the given AST node under the given variable assignment.
    Wraps calculations in `bint` (Bounded Integers) to avoid over and underflows.
    If an overflow occurs, this functions raises an ValueOutOfRangeError.
    Raises an AssertionError in the following cases:
    - loops exceed the configured maximum number of operations
    - list indices are negative or >= the length of the list
    - the right operand of a shift is >= the configuret bit length
    """
    # add custom integer types and assertions to the code.
    # used to ensure no over/underflows occur and loops have a certain maximum number of iterations (see config)
    instrumented_node = BoundInstrumenter().visit(copy.deepcopy(node))
    
    # deep copy so we don't mutate the inner dicts
    localVars = copy.deepcopy(variables)
    localArrays = copy.deepcopy(arrays)
    
    # copy only values since exec doesn't care about secrecy of variables
    # also, wrap everything in a bounded integer. This does two things:
    #   - if there is an over/underflow we didn't catch earlier (e.g. because we evaluated an assignment without other bints), this will throw an error.
    #   - when calling exec later on, all computations will happen over bounded integers, which will ensure there are no over/underflows in e.g. loops.
    localVarValues = wrap_in_bints(localVars, localArrays)

    code = ast.unparse(instrumented_node)

    # execute the code within the context of the local variables
    try:
        exec(code, {"bint": bint, "ValueOutOfRangeError": ValueOutOfRangeError}, localVarValues)
    except AssertionError as e:
        # print(code)
        raise e

    # update variables. Also, remove bint wrappers.
    for var in localVarValues:
        # skip arrays
        if var in localArrays: continue
        if isinstance(localVarValues[var], list): continue
        if var not in localVars:
            localVars[var] = {}
        localVars[var]['value'] = localVarValues[var]
        # some local values are of type bint. Unwrap them again
        while isinstance(localVars[var]['value'], bint):
            localVars[var]['value'] = localVars[var]['value'].value

    # update arrays
    for array in localVarValues:
        # skip ints
        if array in localVars: continue
        if array not in localArrays:
            localArrays[array] = {}
        result = []
        for val in localVarValues[array]:
            v = val   
            # some local values are of type bint. Unwrap them again
            while isinstance(v, bint):
                v = v.value
            result.append(v)
        localArrays[array]['values'] = result

    return (localVars, localArrays)

def evaluate_statement(variables, arrays, statement):
    # like in `execute_code`, wrap values in bint wrappers to avoid over/underflows
    varValues = wrap_in_bints(variables, arrays)

    # wrap stuff in bints and bint(<variable>).value
    #   this is important since statements can contain expressions like `x[variable]` where variable is a bint.
    #   therefore, we need to wrap it s.t. we have `x[bint(variable).value]`
    instrumented_node = BoundInstrumenter().visit(ast.parse(statement))
    instrumented_statement = ast.unparse(instrumented_node)
    result = eval(instrumented_statement, {"bint": bint, "ValueOutOfRangeError": ValueOutOfRangeError}, varValues)

    # unwrap bints
    if isinstance(result, list):
        return [v.value if isinstance(v, bint) else v for v in result]
    else:
        return result


def test_ir_program(module, final_state=None):
    tree = copy.deepcopy(module)
    # make sure the values we tracked during code generation are accurate
    if final_state != None:
        for variable, info in final_state["variables"].items():
            tree.body[0].body.append(
                ast.Assert(
                    test=ast.Compare(
                        left=ast.Name(id=variable, ctx=ast.Load()),
                        ops=[ast.Eq()],
                        comparators=[ast.Constant(info['value'])]
                    )
                )
            )
        
        for array, info in final_state["arrays"].items():
            # for each field in the array
            for idx, value in enumerate(info["values"]):
                assert_statement = ast.Assert(
                    test=ast.Compare(
                        left=ast.Subscript(value=ast.Name(id=array, ctx=ast.Load()), slice=ast.Constant(idx), ctx=ast.Load()),
                        ops=[ast.Eq()],
                        comparators=[ast.Constant(value)]
                    )
                )
                tree.body[0].body.append(assert_statement)
    
    # add call to main function
    tree.body.append(
        ast.Expr(
            ast.Call(
                func=ast.Name(id=config.get("MPC_MAIN_FUNCTION_NAME"), ctx=ast.Load()),
                args=[],
                keywords=[],
            )
        )
    )
    ast.fix_missing_locations(tree)
    execute_code({}, {}, tree)