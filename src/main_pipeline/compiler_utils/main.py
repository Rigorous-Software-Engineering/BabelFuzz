import subprocess
import os
import traceback

from .mpspdz import MPSPDZCompiler
from .emp import EMPCompiler
from .silph import SilphCompiler
from .ezpc import EzPCCompiler
from src.main_pipeline.intermediate_representation import load_ir, ir_ast
from src.global_utils import config

compilerInterface = None

def expand_path(path):
    return  os.path.abspath(os.path.expanduser(path))

def init_compiler():
    global compilerInterface
    dsl = config.get("SUPPORTED_DSL")

    if "mpspdz" in dsl:
        mpspdz_root_dir = expand_path(config.get("MPSPDZ_ROOT_DIR"))
        execution_script_path = os.path.join(mpspdz_root_dir, "Scripts", config.get_nested(["EXECUTION_OPTIONS", "SCRIPT_NAME"]))
        compilerInterface = MPSPDZCompiler(
            COMPILER_ROOT_DIR=mpspdz_root_dir,
            EXECUTION_SCRIPT_PATH=execution_script_path,
        )
    elif dsl == "emp":
        compilerInterface = EMPCompiler(
            COMPILER_ROOT_DIR="",
        )
    elif dsl == "silph":
        silph_root_dir = expand_path(config.get("SILPH_ROOT_DIR"))
        compilerInterface = SilphCompiler(
            COMPILER_ROOT_DIR=silph_root_dir,
        )
    elif dsl == "ezpc-arithmetic" or dsl == "ezpc-binary":
        ezpc_root_dir = expand_path(config.get("EZPC_ROOT_DIR"))
        compilerInterface = EzPCCompiler(
            COMPILER_ROOT_DIR=ezpc_root_dir,
        )

def compile_DSL(program_paths_with_options):
    global compilerInterface
    
    results = {
        "errors":{},
        "timeouts": {},
        "successes":{},
        "compile_errors_program_paths": []
    }
    
    # program_paths_with_options contains elements of the form {"path": program_path, "test_dir": test_dir, "options": options}
    for p in program_paths_with_options:
        prog_path = p["path"]
        compiler_options = p["options"]
        test_dir = p["test_dir"]
        
        try:
            compilerInterface.compile(test_dir, prog_path, compiler_options)
            results["successes"][test_dir] = prog_path
        except subprocess.TimeoutExpired as e:
            results["timeouts"][test_dir] = f"Program for {test_dir} timed out."
        except Exception as e:
            results["compile_errors_program_paths"].append(test_dir)
            results["errors"][test_dir] = e

    return results

def get_outputs(program_paths_and_directories, ir_paths):
    global compilerInterface
    
    results = {
        "errors":{},
        "timeouts": {},
        "successes":{}
    }

    # for emp, we need to generate unique ports for each program so there is no interference when executing in parallel
    # highest: 65,535.
    first_port = config.get("FIRST_PORT")
    # we usually run multiple instances of this framework in parallel and don't want the ports to clash
    process_number = int(config.get("PROCESS_TAG"))
    
    # for each process, we need as many ports as there are parties in one execution.
    # e.g. MP-SPDZ needs one port per party
    parties_num = config.get("PARTIES_NUM")
    start_port = first_port + process_number * parties_num

    for prog_and_dir, mutation_ir_path in zip(program_paths_and_directories, ir_paths):
        program_path = prog_and_dir["program_path"]
        test_dir = prog_and_dir["test_dir"]
        inputs = ir_ast.get_all_inputs(load_ir(mutation_ir_path))
        run_options = {"port": start_port}
        
        try:
            # get the checksum for the program
            checksum = compilerInterface.run_program_with_retry(test_dir, program_path, inputs, run_options)
            results["successes"][test_dir] = checksum
        except (subprocess.TimeoutExpired, TimeoutError) as e:
            results["timeouts"][test_dir] = f"Program at {test_dir} timed out."
        except Exception as e:
            # print(traceback.format_exc())
            results["errors"][test_dir] = e

    return results
