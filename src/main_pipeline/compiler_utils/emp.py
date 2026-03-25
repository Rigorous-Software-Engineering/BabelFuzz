import os
import subprocess
import time

from .utils import kill_process_recursive
from .compiler_interface import Compiler
from src.global_utils import config

# note: cmake/make workflow adapted from https://github.com/MPC-SoK/frameworks.
#       for the paper, see doi 10.1109/SP.2019.00028
cmake_file_contents = """cmake_minimum_required (VERSION 3.0)
find_path(EMP_TOOL_CMAKE_DIR NAMES emp-tool-config.cmake PATH_SUFFIXES cmake lib/cmake/emp-tool lib64/cmake/emp-tool)
get_filename_component(EMP_TOOL_CMAKE_DIR_ABS "${EMP_TOOL_CMAKE_DIR}" ABSOLUTE)
if(EMP_TOOL_CMAKE_DIR_ABS MATCHES ".*/lib64?/cmake/emp-tool$")
    get_filename_component(_emp_prefix "${EMP_TOOL_CMAKE_DIR_ABS}" DIRECTORY)
    get_filename_component(_emp_prefix "${_emp_prefix}" DIRECTORY)
    get_filename_component(_emp_prefix "${_emp_prefix}" DIRECTORY)
elseif(EMP_TOOL_CMAKE_DIR_ABS MATCHES ".*/cmake$")
    get_filename_component(_emp_prefix "${EMP_TOOL_CMAKE_DIR_ABS}" DIRECTORY)
else()
    set(_emp_prefix "${EMP_TOOL_CMAKE_DIR_ABS}")
endif()
set(CMAKE_FOLDER "${_emp_prefix}")
include(${EMP_TOOL_CMAKE_DIR_ABS}/emp-tool-config.cmake)
include(${CMAKE_FOLDER}/cmake/emp-base.cmake)
include(${CMAKE_FOLDER}/cmake/enable_rdseed.cmake)
find_package(emp-sh2pc REQUIRED)
include_directories(${EMP-SH2PC_INCLUDE_DIRS})
ENABLE_TESTING()
macro (add_test_executable_with_lib _name libs)
    add_executable(${_name} "../${_name}.cpp")
    target_link_libraries(${_name} ${EMP-OT_LIBRARIES})
endmacro()
macro (add_test_case _name)
    add_test_executable_with_lib(${_name} "")
    add_test(NAME ${_name} COMMAND "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/../${_name}" WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}/")
endmacro()
macro (add_test_case_with_run _name)
    add_test_executable_with_lib(${_name} "")
    add_test(NAME ${_name} COMMAND "./run" "${CMAKE_RUNTIME_OUTPUT_DIRECTORY}/../${_name}" WORKING_DIRECTORY "${CMAKE_SOURCE_DIR}/")
endmacro()
"""

class EMPCompiler(Compiler):

    def __init__(self, COMPILER_ROOT_DIR):
        super().__init__(COMPILER_ROOT_DIR)

    def add_EMP_cmake_file(self, program_path, directory):
        program_name = os.path.basename(program_path).split(".")[0]
        file_path = os.path.join(directory, "CMakeLists.txt")
        file_contents = cmake_file_contents + f"add_test_case_with_run({program_name})"
        with open(file_path, "w") as makefile:
            makefile.write(file_contents)

    def compile(self, test_dir, program_path, compile_options):
        program_name = os.path.basename(program_path).split(".")[0]
        try:
            self.add_EMP_cmake_file(program_path, test_dir)
            build_dir = os.path.join(test_dir, "build")
            command = ["cmake", "-S", ".", "-B", build_dir]
            command2 = ["cmake", "--build", build_dir, "--target", program_name]
            
            # update the environment so we use the correct EMP version
            env = os.environ.copy()
            emp_root_dir = config.get("EMP_ROOT_DIR")
            if emp_root_dir:
                existing_prefix = env.get("CMAKE_PREFIX_PATH")
                env["CMAKE_PREFIX_PATH"] = f"{emp_root_dir}:{existing_prefix}" if existing_prefix else emp_root_dir

            p1 = subprocess.run(command, cwd=test_dir, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                universal_newlines=True, timeout=config.get("TIMEOUT"), process_group=0)
            p2 = subprocess.run(command2, cwd=test_dir,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                universal_newlines=True, timeout=config.get("TIMEOUT"), process_group=0)
            try:
                p1.check_returncode()
                p2.check_returncode()
            except subprocess.CalledProcessError as e:
                raise Exception(p2.stdout)
        except subprocess.TimeoutExpired as e:
            raise e
    
    def run_program(self, test_dir, program_path, inputs, run_options = None):
        # setup files that provide the player input
        program_name = os.path.basename(program_path).split(".")[0]
        player_data_dir_path = os.path.join(test_dir, "data")
        if len(inputs.keys()) != 0:
            # create directory for files containing inputs of players
            os.makedirs(player_data_dir_path, exist_ok=True)

            # for all players
            for player, variables in inputs.items():
                file_name = f"P{player}"
                file_path = os.path.join(player_data_dir_path, file_name)
                values = []
                for k,info in variables.items():
                    values.append(str(info["value"]))
                with open(file_path, "w") as player_file:
                    player_file.write("\n".join(values))

        return self.run_emp(test_dir, program_name, run_options["port"])
    
    def run_emp(self, test_dir, program_name, port):
        bin_path = os.path.join(test_dir, "build", "bin", program_name)
        bitsize = str(config.get_nested(["EXECUTION_OPTIONS", "BIT_LENGTH"]))

        command_p1 = [bin_path, "1", str(port), bitsize]
        command_p2 = [bin_path, "2", str(port), bitsize]

        p1 = None
        p2 = None

        try:
            p1 = subprocess.Popen(command_p1, cwd=test_dir,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                universal_newlines=True)
            time.sleep(0.1)
            p2 = subprocess.Popen(command_p2, cwd=test_dir,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                universal_newlines=True)
            
            try:
                p1.wait(timeout=config.get("EX_TIMEOUT"))
                p2.wait(timeout=config.get("EX_TIMEOUT"))
                result = p2.stdout.read()
                result = result.split("\n")
                checksum_line = [match for match in result if config.get("CHECKSUM") in match]
                if len(checksum_line) == 0:
                    raise Exception("No checksum found")
                # return the calculated checksum
                return checksum_line[0].split(":")[1].strip()
            except subprocess.CalledProcessError as e:
                exc = Exception(p1.stdout)
                raise exc
        except subprocess.TimeoutExpired as e:
            raise e
        finally:
            # kill processes if they have not stopped yet
            if p1 is not None:
                kill_process_recursive(p1.pid)
            if p2 is not None:
                kill_process_recursive(p2.pid)
