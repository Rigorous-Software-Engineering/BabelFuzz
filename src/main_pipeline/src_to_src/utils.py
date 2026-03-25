from ast import *

def store_translation(output_path, translation):
    with open(output_path, 'w') as file:
        file.write(translation)

class SecrecyVisitor(NodeVisitor):
    """
    Used to check if an expression is secret.
    Visits all involved variables and checks secrecy value.
    If one is secret, the whole expression is.
    """
    def __init__(self, is_secret_fun):
        self.is_secret_fun = is_secret_fun
        self.is_secret = False
        self.contains_variables = False

    def visit_Name(self, node):
        # check if variable is secret
        self.is_secret = self.is_secret or self.is_secret_fun(node.id, node)
        self.contains_variables = True

    def check(self, node):
        self.visit(node)
        return (self.is_secret, self.contains_variables)