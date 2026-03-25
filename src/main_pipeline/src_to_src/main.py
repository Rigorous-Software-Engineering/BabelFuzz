import traceback
from .utils import store_translation
from src.main_pipeline.intermediate_representation import load_ir
from .ir_to_mpspdz import IrToMPSPDZ
from .ir_to_emp import IrToEMP
from .ir_to_silph import IrToSilph
from .ir_to_ezpc import IrToEzPC

def translate_to(dsl, program_path, output_path):
    """
    Translate a program to a specific DSL.
    """
    tree = load_ir(program_path)

    if dsl == "mpspdz-field" or dsl == "mpspdz-ring":
        translator = IrToMPSPDZ(tree, use_ints=True, secure_type="sint", clear_type="cint", loop_arg_type="cint")
    elif dsl == "mpspdz-field-fixed":
        # translate all numbers to fixed point
        translator = IrToMPSPDZ(tree, use_ints=False, secure_type="sfix", clear_type="cfix", loop_arg_type="cint")
    elif dsl == "mpspdz-binary":
        # cint does not exist in binary circuits. Use regint instead
        translator = IrToMPSPDZ(tree, use_ints=True, secure_type="sint", clear_type="regint", loop_arg_type="regint")
    elif dsl == "mpspdz-emulate":
        # emulation does not support inputs from multiple parties, so don't use them
        translator = IrToMPSPDZ(tree, use_inputs=False, secure_type="sint", clear_type="cint", loop_arg_type="cint")
    elif dsl == "emp":
        translator = IrToEMP(tree)
    elif dsl == "silph":
        translator = IrToSilph(tree)
    elif dsl == "ezpc-arithmetic":
        translator = IrToEzPC(tree, "_al")
    elif dsl == "ezpc-binary":
        translator = IrToEzPC(tree, "_bl")
    else:
        raise ValueError(f"DSL {dsl} is not supported.")
    
    try:
        store_translation(output_path, translator.get_translation())
    except Exception as e:
        raise e