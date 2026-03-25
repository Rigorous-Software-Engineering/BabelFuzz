from src.global_utils import config
import pickle
import ast

def store_ir(tree: ast.Module, path: str) -> None:
    with open(path, 'wb') as file:
        pickle.dump(tree, file)

def store_unparsed_ir(tree: ast.Module, path: str) -> None:
    # only store human-readable version if configured
    if config.get("HUMAN_READABLE_IR") == False:
        return
    with open(path, 'w') as file:
        file.write(ast.unparse(tree))

def load_ir(path: str) -> ast.Module:
    with open(path, 'rb') as file:
        return pickle.load(file)