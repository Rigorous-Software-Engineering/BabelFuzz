from abc import ABC, abstractmethod
from ast import NodeVisitor

from src.global_utils import config

class IrToDSL(ABC):
    def __init__(self, tree):
        self.tree = tree

    @abstractmethod
    def get_translation(self):
        """Convert the IR to DSL."""
        raise NotImplementedError


class DSLVisitor(NodeVisitor):
    """implements common syntax across multiple DSLs. Override if necessary"""

    current_indent_level = 0
    
    def __init__(self):
        self.result_code = []
        self.indents = config.get("INDENTS")

    def print_line(self, line):
        l = self.indents * self.current_indent_level + line
        self.result_code.append(l)

    def print_body(self, body):
        # indent body
        self.current_indent_level += 1
        for expr in body:
            self.visit(expr)
        self.current_indent_level -= 1
    

    def visit_Constant(self, node):
        return str(node.value)
    
    def visit_Name(self, node):
        return node.id
    
    # ARITHMETIC OPS
    def visit_BinOp(self, node):
        l = self.visit(node.left)
        r = self.visit(node.right)
        op = self.visit(node.op)
        return f"({l} {op} {r})"
    
    def visit_Add(self, node):
        return "+"

    def visit_Sub(self, node):
        return "-"

    def visit_Mult(self, node):
        return "*"

    def visit_Div(self, node):
        return "/"
    
    def visit_USub(self, node):
        return "-"
    
    def visit_RShift(self, node):
        return ">>"
    
    def visit_LShift(self, node):
        return "<<"
    
    def visit_Pow(self, node):
        return "**"
    
    def visit_FloorDiv(self, node):
        return "//"
    
    def visit_Mod(self, node):
        return "%"
    
    def visit_BitAnd(self, node):
        return "&"

    def visit_BitOr(self, node):
        return "|"
    
    def visit_BitXor(self, node):
        return "^"

    # BOOL OPS
    def visit_BoolOp(self, node):
        op = self.visit(node.op)
        operands = []
        for o in node.values:
            operands.append(self.visit(o))
        return "(" + op.join(operands) + ")"
    
    def visit_Eq(self, node):
        return "=="

    def visit_NotEq(self, node):
        return "!="

    def visit_Lt(self, node):
        return "<"

    def visit_LtE(self, node):
        return "<="

    def visit_Gt(self, node):
        return ">"

    def visit_GtE(self, node):
        return ">="
    
    def visit_Expr(self, node):
        # this happens when e.g. a function call is not inside an assignment, but just called in its own line
        self.print_line(self.visit(node.value))
        return super().visit_Expr(node)

    def visit_Compare(self, node):
        comparators = [self.visit(node.left)] + [self.visit(comp) for comp in node.comparators]
        ops = [self.visit(op) for op in node.ops]

        combined = []
        for comp, op in zip(comparators, ops):
            combined.append(comp)
            combined.append(op)
        combined.append(comparators[-1])
        return "(" + " ".join(combined) + ")"