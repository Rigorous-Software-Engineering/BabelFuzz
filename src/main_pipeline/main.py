import os
import datetime
import traceback
import shutil
import time
import json

from src.global_utils import config, global_random
from .codegen import create_seeds
from .metamorphic_relations import gen_mutations, choose_compiler_options, get_original_output, test_mutations
from .src_to_src import translate_to
from .compiler_utils import compile_DSL, init_compiler, get_outputs, get_compiler_options
from src.global_utils.global_utils import create_dir, move_log, log_line, log_heading, log_summary, console_line, console_replacement_line
from src.global_utils import global_utils as global_utils

def cleanup(log_file):
    if config.get("KEEP_PROGRAMS", False):
        return
    for i in range(1, 6):
        try:
            shutil.rmtree(config.get("TEST_DIR"))
            break
        except OSError as e:
            log_line(log_file, f"OS Error while removing {e.filename}: {e.strerror}")
            if i == 5:
                raise e
            log_line(log_file, f"waiting {i * 10} seconds until retry...")
            time.sleep(i * 10)

def setup(log_tag, log_prefix = ""):
    log_dir = config.get("LOG_DIR")
    miscomp_dir = os.path.join(log_dir, "miscompilations")
    comp_error_dir = os.path.join(log_dir, "compiler_errors")
    comp_timeout_dir = os.path.join(log_dir, "compiler_timeouts")
    ex_timeout_dir = os.path.join(log_dir, "execution_timeouts")
    other_dir = os.path.join(log_dir, "other_errors")
    ongoing_dir = config.get("ONGOING_LOG_DIR")

    log_id = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S.%f")
    if log_tag != "":
        log_tag = f"{log_tag}_"
    ongoing_log_name = f"{log_prefix}{log_tag}ongoing_log_" + log_id + ".txt"
    final_log_name = f"{log_prefix}{log_tag}log_" + log_id + ".txt"
    log_file = os.path.join(ongoing_dir, ongoing_log_name)

    return (
        miscomp_dir,
        comp_error_dir,
        comp_timeout_dir,
        ex_timeout_dir,
        other_dir,
        final_log_name,
        log_file
    )

def get_ir_path_for_dsl_path(dsl_path):
    # basically navigate up to the parent dir and replace the dsl file extension by the one for the ir
    file_name = os.path.basename(dsl_path)
    ir_path = os.path.join(os.path.dirname(os.path.dirname(dsl_path)), file_name)
    ir_path = ir_path.replace(config.get("FILE_EXTENSION_FOR_DSL"), config.get("SEED_FILE_EXTENSION"))
    return ir_path           

def get_num_of_comp_options():
    possible_options = get_compiler_options(config.get("COMPILER_OPTIONS"))
    return min(len(possible_options), config.get("OPTIONS_PER_RUN", len(possible_options)))

def update_timestamp(last_timestamp, timings, field):
    new_timestamp = time.time()
    seconds_passed = new_timestamp - last_timestamp
    timings[field] += seconds_passed
    return new_timestamp

# MAIN FUNCTIONALITY

def generate_seeds(test_dir_path, log_file, run_tests=False):
    log_heading(log_file, "Generating seed programs")
    
    # we'll need to access these directories later
    seed_program_dirs = []
    programs_generated = 0
    gen_skipped = 0
    gen_errors = 0

    log_counter = 0

    program_paths = []
    human_readable_paths = []

    console_replacement_line(f"\tgenerating {config.get('NUM_SEED_PROGRAMS')} programs...")
    for i in range(config.get("NUM_SEED_PROGRAMS")):
        log_counter += 1

        # format: 0000 ... 9999
        number_str = f"{i:04}"
        dir_path = os.path.join(test_dir_path, number_str)
        create_dir(dir_path)
        seed_program_dirs.append(dir_path)

        program_path = os.path.join(dir_path, f"p{number_str}{config.get('SEED_FILE_EXTENSION')}")
        human_readable_path = os.path.join(dir_path, f"p{number_str}.py")

        if os.path.exists(program_path):
            log_line(log_file, f"Skipping {program_path} because it already exists")
            gen_skipped += 1
            continue

        program_paths.append(program_path)
        human_readable_paths.append(human_readable_path)

    
    results = create_seeds(output_paths=program_paths, human_readable_paths=human_readable_paths, run_tests=run_tests)
    if len(results["errors"].keys()) != 0:
        log_line(log_file, f"Errors:")
        for k,v in results['errors'].items():
            log_line(log_file, f"\t{k}: {v}")
            gen_errors += 1

    if len(results["successes"].keys()) != 0:
        log_line(log_file, f"Successes:")
        for prog_path, succ in results["successes"].items():
            log_line(log_file, f"\t{prog_path}: {succ}")
            programs_generated += 1


    console_line(f"\tdone." + " "*30)

    log_summary(log_file, [
        f"Generated {programs_generated} programs.",
        f"Skipped {gen_skipped} programs.",
        f"Errors: {gen_errors}.",
    ])

    return (seed_program_dirs, gen_errors)

def generate_mutations(seed_program_dirs, log_file):
    log_heading(log_file, "Generating modified versions using MRs")

    mut_skipped = 0

    program_paths = []
    mutation_paths = []
    human_readable_paths = []

    for dir_path in seed_program_dirs:
        # if there are more than 2 files, there have already been mutations
        if len(os.listdir(dir_path)) > 2:
            log_line(log_file, f"Skipping {dir_path} because it already contains mutations")
            mut_skipped += 1
            continue
        # loop over all files in the current directory
        for file in os.listdir(dir_path):
            if not file.endswith(config.get("SEED_FILE_EXTENSION")): continue
            program_path = os.path.join(dir_path, file)

            # create <config.get("NUM_MUTATIONS")> mutated versions of the program
            for i in range(config.get("NUM_MUTATIONS")):
                # mutated programs have the name format: <programName>_m00.ir ... <programName>_m99.ir
                mut_suffix = config.get("MUT_PREFIX") + str(i).zfill(2) + config.get("SEED_FILE_EXTENSION")
                mutation_path = program_path.replace(config.get("SEED_FILE_EXTENSION"), mut_suffix)
                human_readable_path = mutation_path.replace(config.get("SEED_FILE_EXTENSION"), ".py")
                program_paths.append(program_path)
                mutation_paths.append(mutation_path)
                human_readable_paths.append(human_readable_path)

    results = gen_mutations(program_paths, mutation_paths, human_readable_paths)
    
    if len(results["errors"].keys()) != 0:
        log_line(log_file, f"Errors:")
        for k,v in results['errors'].items():
            log_line(log_file, f"\t{k}: {v}")

    if len(results["successes"].keys()) != 0:
        log_line(log_file, f"Successes:")
        for prog_path, succ in results["successes"].items():
            log_line(log_file, f"\t{prog_path}: {succ}")
    
    console_line(f"\tdone." + " "*30)

    log_summary(log_file, [
        f"Generated {len(results['successes'].keys())} mutations.",
        f"Skipped mutating {mut_skipped} seed programs.",
        f"Errors: {len(results['errors'].keys())}.",
    ]) 

def get_expected_outputs(seed_program_dirs, log_file, use_python_output):
    # if we don't compare the MPC results to the python output
    if not use_python_output:
        return {seed_path: None for seed_path in seed_program_dirs}
    
    log_heading(log_file, "Executing Seed Programs")
    
    skipped_dirs = []
    expected_output_per_program = {}

    programs_passed = 0
    log_seed_counter = 0

    for dir_path in seed_program_dirs:
        log_seed_counter += 1

        console_replacement_line(f"\tSeed {log_seed_counter}/{config.get('NUM_SEED_PROGRAMS')}...")

        # loop over all files in the current directory
        # find path for the original program and for all mutated programs
        original_program_path = None
        for file in os.listdir(dir_path):
            if not file.endswith(config.get("SEED_FILE_EXTENSION")): continue
            if config.get("MUT_PREFIX") not in file: 
                original_program_path = os.path.join(dir_path, file)
            
        # if there is no original program, skip this directory
        if original_program_path is None:
            log_line(log_file, f"Skipping {dir_path} because there is no original program")
            skipped_dirs.append(dir_path)
            continue
        
        original_output = get_original_output(original_program_path)
        expected_output_per_program[dir_path] = original_output

        log_line(log_file, f"Expected Output for {dir_path}: {original_output}")
        programs_passed += 1

    console_line(f"\tdone." + " "*30)

    log_summary(log_file, [
        f"Got Outputs for {programs_passed} programs.",
        f"Skipped {len(skipped_dirs)} seed programs.",
    ])

    return expected_output_per_program

def check_mutations(seed_program_dirs, log_file):
    log_heading(log_file, "Testing equivalence of MRs")
    
    skipped_dirs = []
    skipped_programs = []
    expected_output_per_program = {}
    programs_passed = 0

    log_seed_counter = 0

    for dir_path in seed_program_dirs:
        log_seed_counter += 1

        # loop over all files in the current directory
        # find path for the original program and for all mutated programs
        original_program_path = None
        mutated_paths = []
        for file in os.listdir(dir_path):
            if not file.endswith(config.get("SEED_FILE_EXTENSION")): continue
            if config.get("MUT_PREFIX") not in file: 
                original_program_path = os.path.join(dir_path, file)
            else:
                mutated_paths.append(os.path.join(dir_path, file))
            
        # if there is no original program, skip this directory
        if original_program_path is None:
            log_line(log_file, f"Skipping {dir_path} because there is no original program")
            skipped_dirs.append(dir_path)
            continue

        # if there are no mutated programs, skip this directory
        if len(mutated_paths) == 0:
            log_line(log_file, f"Skipping {dir_path} because there are no mutated programs")
            skipped_dirs.append(dir_path)
            continue

        # test equivalence of the original program and all mutated programs
        # log and skip bad mutations
        test_res = test_mutations(original_program_path, mutated_paths)
        
        original_output, bad_mutations, log = test_res["expected_output"], test_res["bad_mutations"], test_res["log"]
        expected_output_per_program[dir_path] = original_output

        log_line(log_file, f"{dir_path}:")
        # logging
        for line in log:
            log_line(log_file, f"\t{line}")
        skipped_programs += bad_mutations            
        programs_passed += config.get("NUM_MUTATIONS") - len(bad_mutations)

    # update relevant directories
    seed_program_dirs = [d for d in seed_program_dirs if d not in skipped_dirs]

    log_summary(log_file, [
        f"Passed: {programs_passed}.",
        f"Skipped testing {len(skipped_dirs)} seed programs.",
        f"Bad Mutations: {len(skipped_programs)}.",
    ])

    return skipped_programs

def translate_to_dsl(seed_program_dirs, skipped_programs, log_file):
    log_heading(log_file, "Translating programs to MPC DSLs")

    dsl = config.get("SUPPORTED_DSL")
    # save relevant paths for compilation/execution later
    translation_paths = []

    translate_skipped_seeds = 0
    translate_errors = 0
    translate_successes = 0

    for dir_path in seed_program_dirs:
        # file extension of the output depends on DSL
        extension = config.get("FILE_EXTENSION_FOR_DSL")
        # check if directory for this DSL exists, if not create it
        dsl_dir = os.path.join(dir_path, dsl)
        if not create_dir(dsl_dir):
            log_line(log_file, f"Skipping {dsl_dir} because it already exists")
            translate_skipped_seeds += 1
            # add existing translations to result object
            for file in os.listdir(dsl_dir):
                if file.endswith(extension) and "temp" not in file:
                    translation_paths.append(os.path.join(dsl_dir, file))
            continue

        # translate all files in the directory to the specific DSL
        # to prevent complications when compiling in parallel, create a directory for each translation
        for file in os.listdir(dir_path):
            if not file.endswith(config.get("SEED_FILE_EXTENSION")): continue
            program_path = os.path.join(dir_path, file)
            # skip bad mutations
            if program_path in skipped_programs: continue

            # create directory for the translation
            file_basename = os.path.basename(file).split(".")[0]
            filename = file_basename + extension
            output_path = os.path.join(dsl_dir, filename)
            translation_paths.append(os.path.abspath(output_path))

            try:
                translate_to(dsl, program_path, output_path)
            except Exception as e:
                log_line(log_file, f"Error translating {program_path} to {dsl}:\n{traceback.format_exc()}")
                translate_errors += 1
                continue
            translate_successes += 1

    log_summary(log_file, [
        f"Skipped translating {translate_skipped_seeds} seed programs.",
        f"Translation Errors: {translate_errors}.",
        f"Continuing with {translate_successes} translated programs (including seeds).",
    ])

    return translation_paths

def compile_to_mpc(program_paths, log_file):
    log_heading(log_file, "Compiling to MPC executables")

    compile_errors_program_paths = []

    compilation_successes = 0
    timeouts = 0

    # will contain objects of the form { "test_dir": test_dir, "program_path": program_path }
    successful_compilations = []

    console_replacement_line(f"\tcompiling..." + " "*20)

    programs_options = []

    # all valid combinations of compiler options for this dsl
    compile_options = get_compiler_options(config.get("COMPILER_OPTIONS"))
    # for each translated program
    for program_path in program_paths:
        # this is the directory of the dsl, e.g. "out/<process_number>/<test_number>/emp"
        dsl_dir = os.path.dirname(program_path)

        # choose a random subset of the valid compiler options
        ir_path = get_ir_path_for_dsl_path(program_path)
        chosen_options = choose_compiler_options(ir_path, compile_options)

        # for each chosen option combination
        for options in chosen_options:
            options_string = ""
            if len(options) != 0:
                options_string = "_" + "".join(options)
                for substr in [" ", "-", "+", "\"", "'"]:
                    options_string = options_string.replace(substr, "")
            file_basename = os.path.basename(program_path).split(".")[0]

            # create a separate directory for the compilation artifacts for each combination of comp options
            output_dir_path = os.path.join(dsl_dir, file_basename + options_string)
            create_dir(output_dir_path)
            programs_options.append({
                "path": program_path,
                "test_dir": output_dir_path,
                "options": options
            })


    # compile all programs for this dsl
    results = {}
    error_occurred = False
    try:
        results = compile_DSL(programs_options)
    except Exception as e:
        log_line(log_file, f"Error compiling programs:\n{e}")
        compile_errors_program_paths += [p["path"] for p in programs_options]
        error_occurred = True

    if not error_occurred:
        if len(results["errors"].keys()) != 0:
            log_line(log_file, f"Errors:")
            for k,v in results['errors'].items():
                log_line(log_file, f"\t{k}: {v}")

        if len(results["timeouts"].keys()) != 0:
            log_line(log_file, f"Timeouts:")
            for k,v in results['timeouts'].items():
                timeouts += 1
                log_line(log_file, f"\t{k}: {v}")
        
        if len(results["successes"].keys()) != 0:
            # log_line(log_file, f"Successes:")

            # for successes, the results object contains both the path to the compilation directory (key)
            # and the path to the original translation of the program that was compiled in that directory (value)
            for test_dir, program_path in results["successes"].items():
                successful_compilations.append({
                    "test_dir": test_dir,
                    "program_path": program_path
                })
                # log_line(log_file, f"\t{prog_path}: {succ}")
                compilation_successes += 1
        
        compile_errors_program_paths += results["compile_errors_program_paths"]
        console_line(f"\tdone." + " "*20)

    # logging
    log_summary(log_file, [
        f"Successful Compilations: {compilation_successes}",
        f"Compilation Errors: {len(compile_errors_program_paths)}.",
    ])

    return (successful_compilations, timeouts, compile_errors_program_paths)

def get_mpc_outputs(successfully_compiled, log_file):
    log_heading(log_file, "Running MPC programs")

    successful_executions = 0
    errors = 0
    timeouts = 0
    
    results = {}
    
    ir_paths = []

    # successfully_compiled contains a list of the form { "test_dir": test_dir, "program_path": program_path } for each dsl
    for item in successfully_compiled:
        program_path = item["program_path"]
        ir_path = get_ir_path_for_dsl_path(program_path)
        ir_paths.append(ir_path)

    res = {}

    try:
        res = get_outputs(successfully_compiled, ir_paths)
    except Exception as e:
        log_line(log_file, f"Error executing mpc programs:\n{e}")

    if len(res["errors"].keys()) != 0:
        log_line(log_file, f"Errors:")
        for k,v in res['errors'].items():
            log_line(log_file, f"\t{k}: {v}")
            errors += 1

    if len(res["timeouts"].keys()) != 0:
        log_line(log_file, f"Timeouts:")
        for k,v in res['timeouts'].items():
            log_line(log_file, f"\t{k}: {v}")
            timeouts += 1
    
    if len(res["successes"].keys()) != 0:
        # log_line(log_file, f"Successes:")
        for dsl_dir, succ in res["successes"].items():
            # log_line(log_file, f"\t{dsl_dir}: {succ}")
            successful_executions += 1

    results = res

    # logging
    log_summary(log_file, [
        f"Successful Executions: {successful_executions}.",
        f"Errors: {errors}.",
        f"Timeouts: {timeouts}",
    ])


    return results

def compare_results(execution_results, expected_output_per_program, log_file):
    log_heading(log_file, "Comparing Results")

    successful_tests = 0
    other_errors = 0
    miscompilations = 0

    # for each seed program
    for seed, ground_truth in expected_output_per_program.items():
        log_line(log_file, f"Results for {seed}:")

        # if ground_truth is None, we use the output of each seed as the expected result
        expected_result = ground_truth
        # for silph, we need the sum of the result list
        if ground_truth != None and "silph" in config.get("SUPPORTED_DSL"):
            expected_result = sum(ground_truth)

        # logging
        success_lines = []
        error_lines = []
        miscompilation_lines = []

        # get result for the mpc version of the unmutated seed and for the mutations
        # we might have multiple versions of the seed (since we can compile using multiple combinations of flags)
        seed_mpc_results = {}
        mutations_results = {}
        for path, res in execution_results["successes"].items():
            if seed not in path:
                continue
            if config.get("MUT_PREFIX") not in os.path.basename(path):
                seed_mpc_results[path] = res
            else:
                mutations_results[path] = res

        # check all versions of the seed
        for seed_mpc_path, seed_mpc_result in seed_mpc_results.items():
            # if we don't compare with the plain python output (expected_result is None), we compare against the seed output.
            # Just take the first seed result as expected result
            if expected_result == None:
                expected_result = str(seed_mpc_result)
                success_lines.append(f"{seed_mpc_path}: Use this seed output as expected result: {seed_mpc_result}")
            elif str(seed_mpc_result) != str(expected_result):
                miscompilation_lines.append(f"{seed_mpc_path}: Expected: {expected_result}. Got: {seed_mpc_result}")
                miscompilations += 1
            else:
                successful_tests += 1
                success_lines.append(f"{seed_mpc_path}: Expected: {expected_result}. Got: {seed_mpc_result}")

        # this means that we use metamorphic testing but there is an error in the seed program.
        # we can't compare the mutations, so this isn't filed as a miscompilation
        if expected_result == None:
            other_errors += len(seed_mpc_results) + len(mutations_results)
            error_lines.append("No seed program results available for comparison.")
            continue

        # check mutations
        for mutation_path, mutation_result in mutations_results.items():
            if str(mutation_result) != str(expected_result):
                miscompilation_lines.append(f"{mutation_path}: Expected: {expected_result}. Got: {mutation_result}")
                miscompilations += 1
            else:
                successful_tests += 1
                success_lines.append(f"{mutation_path}: Expected: {expected_result}. Got: {mutation_result}")

        if len(success_lines) != 0:
            log_line(log_file, f"\tSuccesses:")
            for line in success_lines:
                log_line(log_file, f"\t\t{line}")

        if len(error_lines) != 0:
            log_line(log_file, f"\tErrors:")
            for line in error_lines:
                log_line(log_file, f"\t\t{line}")

        if len(miscompilation_lines) != 0:
            log_line(log_file, f"\tMiscompilations:")
            for line in miscompilation_lines:
                log_line(log_file, f"\t\t{line}")

    log_summary(log_file, [
        f"Successful Tests: {successful_tests}.",
        f"Miscompilations: {miscompilations}.",
        f"Other Errors: {other_errors}",
    ])

    # return unique list of DSLs in which miscompilations happened, and the number of other errors
    return (miscompilations, other_errors)

def main_correctness(log_tag = "", silent = False, mutate = False, use_python_output = True):
    """
    Main Pipeline.
    Generates seed programs, mutates them (if configured), translates them to compiler-specific DSLs.
    Compiles programs and compares the output to the plain python output.
    """

    # init randomness used by the whole framework
    seed = config.get("RANDOM_SEED")
    global_random.init(seed=seed)

    if silent:
        global_utils.global_silent = True

    # init interface to compilers
    init_compiler()

    # Step 0: setup test directories and logging
    current_testdir = config.get("TEST_DIR")
    miscomp_dir, comp_error_dir, comp_timeout_dir, ex_timeout_dir, other_dir, final_log_name, log_file = setup(log_tag=log_tag)

    # log config and random seed
    log_heading(log_file, "Config:\n")
    console_line(f"\tSeed: {seed}")
    console_line(f"Mode: {config.get('TESTING_MODE', 'mtdt')}")
    console_line(f"\tProfile: {config.get('SUPPORTED_DSL')}")
    log_line(log_file, json.dumps(config.get_all(), indent=4))

    errors_occurred = False

    # keep track of how long each step takes for experiments
    timings = {
        "seed_gen": 0.0,
        "mutation": 0.0,
        "execute_python": 0.0,
        "translate_to_dsl": 0.0,
        "compile_mpc": 0.0,
        "run_mpc": 0.0,
        "compare_results": 0.0,
        "cleanup": 0.0,
    }

    last_ts = time.time()

    # if specific errors occur, we retry this iteration with an altered config
    tries = 2
    for try_num in range(tries):
        retry = False
        # Step 1: generate seed programs
        ###################################################
        # program p<number>.py is placed in <config.get("TEST_DIR")>/<number>,
        # where date is the date the programs were created, and number is in the range 0000 - 9999
        
        seed_program_dirs, gen_seeds_errors = generate_seeds(current_testdir, log_file)
        last_ts = update_timestamp(last_ts, timings, "seed_gen")

        if gen_seeds_errors != 0:
            errors_occurred = True

        # Step 2: generate modified versions using MRs
        ###################################################
        # for each directory <config.get("TEST_DIR")>/<number>, create <config.get("NUM_MUTATIONS")> mutated versions of the program 
        
        if mutate:
            generate_mutations(seed_program_dirs, log_file)
            last_ts = update_timestamp(last_ts, timings, "mutation")



        # Step 3: get expected outputs
        ###################################################
        # we generate the programs in python, so we can just execute them to get the expected output.
        # only get the python outputs if configured.

        expected_output_per_program = get_expected_outputs(seed_program_dirs, log_file, use_python_output)
        if use_python_output:
            last_ts = update_timestamp(last_ts, timings, "execute_python")



        # Step 4: translate to MPC specific DSLs
        ###################################################
        # for each DSL, create a directory <config.get("TEST_DIR")>/<number>/<DSL> and call translate all IR programs to that DSL
        
        translation_paths = translate_to_dsl(seed_program_dirs, [], log_file)
        last_ts = update_timestamp(last_ts, timings, "translate_to_dsl")

        # Step 5: compile for each supported MPC compiler
        ###################################################
        # for each DSL, compile all programs in the corresponding directory to the specific DSL

        successful_compilations, comp_timeouts, compile_errors_program_paths = compile_to_mpc(translation_paths, log_file)
        last_ts = update_timestamp(last_ts, timings, "compile_mpc")

        if len(compile_errors_program_paths) != 0 or comp_timeouts != 0:
            errors_occurred = True


        # Step 6: execute programs and mutations
        ###################################################
        # for each DSL, execute all programs in the corresponding directory

        execution_results = get_mpc_outputs(successful_compilations, log_file)
        last_ts = update_timestamp(last_ts, timings, "run_mpc")

        ex_timeouts = 0

        if len(execution_results["timeouts"].keys()) != 0:
            errors_occurred = True
            ex_timeouts = len(execution_results["timeouts"].keys())
        if len(execution_results["errors"].keys()) != 0:
            errors_occurred = True

        # Step 7: compare mpc result to expected result
        ###################################################

        miscompilations, other_errors = compare_results(execution_results, expected_output_per_program, log_file)
        last_ts = update_timestamp(last_ts, timings, "compare_results")

        if miscompilations + other_errors != 0:
            errors_occurred = True

        # if there are miscompilations or crashes in MP-SPDZ, it could be because of known issues with array writes.
        # Add the -M flag in this case
        dsl = config.get("SUPPORTED_DSL")
        if "mpspdz" in dsl and (miscompilations != 0 or len(execution_results["errors"]) != 0):
            compiler_options = config.get("COMPILER_OPTIONS")
            # log message when not retrying for the last time
            if try_num < tries - 1:
                log_heading(log_file, "Miscompilations detected. Retrying with different config...")
                retry = True
                # reset the errors flag so the log is not saved if the retry fixes the miscompilations
                errors_occurred = False
            # add the -M flag. See https://mp-spdz.readthedocs.io/en/latest/troubleshooting.html?highlight=protect_memory#order-of-memory-instructions-not-preserved
            compiler_options["required"].append(["-M"])
            config.set("COMPILER_OPTIONS", compiler_options)

        # silph and ezpc sometimes randomly return wrong results.
        # to avoid raising these errors, we retry miscomps in this case.
        # can be turned off via the config
        if config.get("RETRY_MISCOMPS", True) and ("silph" in dsl or "ezpc" in dsl) and miscompilations != 0 and try_num < tries - 1:
            log_heading(log_file, "Miscompilations detected. Retrying to rule out flukes...")
            retry = True
            # reset the errors flag so the log is not saved if the retry fixes the miscompilations
            errors_occurred = False

        if not retry:
            break

    # cleanup
    # remove output dir
    cleanup(log_file)

    returncode = 0

    # if there are no errors, we can delete the log file
    if not errors_occurred:
        os.remove(log_file)
    else:
        # rename it for convenience
        new_log_dir = other_dir
        returncode = 3
        if ex_timeouts != 0:
            new_log_dir = ex_timeout_dir
            returncode = 5
        if comp_timeouts != 0:
            new_log_dir = comp_timeout_dir
            returncode = 4
        if len(compile_errors_program_paths) != 0:
            new_log_dir = comp_error_dir
            returncode = 2
        # special name for miscompilations
        if miscompilations != 0:
            new_log_dir = miscomp_dir
            returncode = 1

        # for certain experiments, we don't need log files
        if config.get("KEEP_LOGS", True):
            move_log(log_file, os.path.join(new_log_dir, final_log_name))
        else:
            os.remove(log_file)


    last_ts = update_timestamp(last_ts, timings, "cleanup")
    return (returncode, timings)

def main_test_mutations(log_tag = "", silent = False):
    """
    Generates programs and checks if the mutations preserve semantics of the original seed.
    """

    # init randomness used by the whole framework
    seed = config.get("RANDOM_SEED")
    global_random.init(seed=seed)

    if silent:
        global_utils.global_silent = True

    # Step 0: setup test directories and logging
    current_testdir = config.get("TEST_DIR")
    miscomp_dir, _comp_error_dir, _comp_timeout_dir, _ex_timeout_dir, other_dir, final_log_name, log_file = setup(log_tag=log_tag, log_prefix="gen_and_test_")

    # log config and random seed
    log_heading(log_file, "Config:\n")
    console_line(f"\tSeed: {seed}")
    console_line(f"\tProfile: {config.get('SUPPORTED_DSL')}")
    log_line(log_file, json.dumps(config.get_all(), indent=4))


    errors_occurred = False

    # Step 1: generate seed programs
    ###################################################
    # program p<number>.py is placed in <config.get("TEST_DIR")>/<number>,
    # where date is the date the programs were created, and number is in the range 0000 - 9999
    
    seed_program_dirs, gen_seeds_errors = generate_seeds(current_testdir, log_file, run_tests=True)

    if gen_seeds_errors != 0:
            errors_occurred = True

    # Step 2: generate modified versions using MRs
    ###################################################
    # for each directory <config.get("TEST_DIR")>/<number>, create <config.get("NUM_MUTATIONS")> mutated versions of the program    
    
    generate_mutations(seed_program_dirs, log_file)


    # Step 3: check programs
    ###################################################
    # we generate the programs and mutations in python, so we can just execute them and check if
    #   the mutated versions exhibit the same behavior as the original program.
    # if not, the mutation is not equivalence preserving and therefore not usable.

    bad_mutations = check_mutations(seed_program_dirs, log_file)

    if len(bad_mutations) != 0:
        errors_occurred = True


    returncode = 0
    
    # if there are no errors, we can delete the log file
    if not errors_occurred:
        os.remove(log_file)
    else:
        # rename it for convenience
        new_log_dir = other_dir
        returncode = 3
        if len(bad_mutations) != 0:
            new_log_dir = miscomp_dir
            returncode = 1
        move_log(log_file, os.path.join(new_log_dir, final_log_name))
    
    return returncode

def main(log_tag = "", silent = False):
    """
    Entry point for the main pipeline.
    Starts the appropriate testing procedure depending on configured mode.
    Assumes the config object has already been initialized (`src.global_utils.config.initialize()`). 
    """
    mode = config.get("TESTING_MODE", "mtdt")
    if mode == "mtdt":
        return main_correctness(log_tag, silent, mutate=True, use_python_output=True)
    elif mode == "mt":
        return main_correctness(log_tag, silent, mutate=True, use_python_output=False)
    elif mode == "dt":
        return main_correctness(log_tag, silent, mutate=False, use_python_output=True)
    elif mode == "test":
        return main_test_mutations(log_tag, silent)

    print(f"Unknown Mode: {mode}")
