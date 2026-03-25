import traceback

from .main import *
from src.main_pipeline.intermediate_representation import load_ir, test_ir_program, get_checksum

def get_original_output(original_program_path):
    original_program = load_ir(original_program_path)
    return get_checksum(original_program)

def test_mutations(original_program_path, mutated_paths):
    """
    Executes the original program and all mutated programs and compares the variables.
    Returns the variables of the original program, the list of bad mutations
    and an error log with the differences in result variables.
    """
    original_program = load_ir(original_program_path)
    expected_checksum = get_checksum(original_program)

    result = {
        "expected_output": expected_checksum,
        "bad_mutations": [],
        "log": []
    }

    for mutated_path in mutated_paths:
        mutated_program = load_ir(mutated_path)

        # first, check if new over/underflows were introduced by the mutation
        try:
            test_ir_program(mutated_program)
        except Exception as e:
            # print(traceback.format_exc())
            result["bad_mutations"].append(mutated_path)
            result["log"].append(f"ERROR in mutation {mutated_path}: {e}")
            continue

        # check if checksum has changed
        mutated_checksum = get_checksum(mutated_program)

        if mutated_checksum != expected_checksum:
            result["bad_mutations"].append(mutated_path)
            result["log"].append(f"ERROR in mutation {mutated_path}: original checksum: {expected_checksum}. mutated checksum: {mutated_checksum}")
            continue
        result["log"].append(f"All checks passed for {mutated_path}: original checksum: {expected_checksum}. mutated checksum: {mutated_checksum}")
    return result
