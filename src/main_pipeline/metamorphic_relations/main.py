import random
import traceback

from src.global_utils import config, global_random
from .mr_interface import MutationNotPossibleException
from .correctness_mr.arithmetic import ArithmeticMutation
from .correctness_mr.loops import LoopsMutation
from .correctness_mr.dead_loops import DeadLoopsMutation
from .correctness_mr.dead_jumps import DeadJumpsMutation
from .correctness_mr.vectorization import VectorizationMutation
from .correctness_mr.vectorization_var import VectorizationVarMutation
from src.main_pipeline.intermediate_representation import load_ir, store_ir, store_unparsed_ir, ir_ast


def process_mut(program_path, mutation_path, human_readable_path, num_mutations, random_seed):
    try:
        log_line = applyMR_file(
            input_path=program_path,
            output_path=mutation_path,
            human_readable_output_path=human_readable_path,
            mutation_number=num_mutations,
            random_seed=random_seed
        )
        return ("success", mutation_path, log_line)
    except Exception as e:
        return ("error", mutation_path, f"Error during mutation:\n\t{e}")

def gen_mutations(program_paths, mutation_paths, human_readable_paths):
    args = []
    for prog_path, mut_path, human_readable_path in zip(program_paths, mutation_paths, human_readable_paths):
        # choose a random seed for every mutated program.
        # this is necessary to make the results reproducible.
        random_seed = global_random.r.randint(0,config.get("RANDOM_RANGE"))
        args.append((prog_path, mut_path, human_readable_path, config.get("MUTATIONS_PER_STEP"), random_seed))

    logs = {
        "successes": {},
        "errors": {},
    }

    for arg in args:
        status, prog_path, result_value = process_mut(*arg)
        if status == "success":
            logs["successes"][prog_path] = result_value
        else:
            logs["errors"][prog_path] = result_value
        logs[prog_path] = result_value

    return logs

def applyMR_file(input_path, output_path, random_seed, human_readable_output_path = None, mutation_number = 1):
    """mutate the program at `input_path` and save the result at `output_path`"""
    # add metadata
    out = applyMR_file_nosave(input_path, mutation_number, random_seed)
    ir_ast.add_parent_attributes(out)
    store_ir(out, output_path)
    store_unparsed_ir(out, human_readable_output_path)
    return f"created mutation."


def applyMR_file_nosave(input_path, mutation_number, random_seed):
    """return the mutated version of the program at the specified path"""
    
    tree = None
    try:
        tree = load_ir(input_path)
    except Exception:
        return

    return applyMR(tree, mutation_number, random_seed)

def applyMR(tree, mutation_number, random_seed):
    """"given the IR representation of a program, return the code of a random mutation"""
    # probability of choosing the respective mutations is dictated by the config
    mutators = [
        ArithmeticMutation,
        LoopsMutation,
        DeadLoopsMutation,
        DeadJumpsMutation,
        VectorizationMutation,
        VectorizationVarMutation
    ]
    weights = [
        config.get("MUT_PROBABILITY")["ARITHMETIC"],
        config.get("MUT_PROBABILITY")["LOOPS"],
        config.get("MUT_PROBABILITY")["DEAD_LOOPS"],
        config.get("MUT_PROBABILITY")["DEAD_JUMPS"],
        config.get("MUT_PROBABILITY")["VECTORIZATION"],
        config.get("MUT_PROBABILITY")["VECTORIZATION_VAR"],
    ]

    # apply the specified number of mutations. Pick a random mutation for every step.
    result = tree

    # create a new Random instance using the given seed
    mr_random = random.Random(random_seed)

    # insert helper inputs used by the MRs
    for name,val in config.get("HELPER_INPUTS").items():
        # input by some random party, does not matter
        ir_ast.insert_helper_input(result, name, val, mr_random.randint(0, config.get("PARTIES_NUM")-1))

    # insert helper arrays
    helper_arrays = config.get("HELPER_ARRAYS")
    for arr_name, info in helper_arrays.items():
        ir_ast.insert_array(result, arr_name, 0, info["isSecret"], config.get("USE_ORAM") and config.get("HELPER_ARRAYS_USE_ORAM"))

    # insert the configured number of correctness MRs (that do not alter the semantics of the seed)
    for _ in range(mutation_number):
        # new seed for every mutation step
        seed = mr_random.randint(0,config.get("RANDOM_RANGE"))
        retries = 0
        # try applying an MR 50 times.
        # If it works or if it fails 50 times, continue
        while retries < 50:
            try:
                ir_ast.add_parent_attributes(result)
                mutator = mr_random.choices(mutators, weights)[0](seed)
                result = mutator.mutate(result, 1)
                break
            except MutationNotPossibleException:
                # if this mutation is not possible, retry
                retries += 1
            # except Exception as e:
            #     print(traceback.format_exc())
            #     raise e
    
    ir_ast.add_parent_attributes(result)

    result.random_seed = random_seed
    return result

def choose_compiler_options(ir_path, options):
    """
    Choose a subset of the possible compile options for a program.
    Number is controlled by the config.
    Options are chosen randomly based on the random seed stored in the IR representation.
    """
    options_num = min(len(options), config.get("OPTIONS_PER_RUN", len(options)))
    
    # if we don't have more options available than are required, return them all
    if options_num >= len(options):
        return options
    
    # otherwise, choose a subset randomly based on the seed stored in the IR
    tree = load_ir(ir_path)
    if not hasattr(tree, "random_seed"):
        raise Exception(f"IR at path {ir_path} has no random_seed attribute")
    
    rand = random.Random(tree.random_seed)
    return rand.sample(options, options_num)
