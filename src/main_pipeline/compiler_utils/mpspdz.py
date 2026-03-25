import os
import subprocess

from .compiler_interface import Compiler
from src.global_utils import config
from .utils import kill_process_recursive

class MPSPDZCompiler(Compiler):

    def __init__(self, COMPILER_ROOT_DIR, EXECUTION_SCRIPT_PATH):
        self.EXECUTION_SCRIPT_PATH = EXECUTION_SCRIPT_PATH
        super().__init__(COMPILER_ROOT_DIR)

    def compile(self, test_dir, program_path, compile_options):
        compile_script_path = os.path.join(self.COMPILER_ROOT_DIR, "compile.py")
        try:
            command = " ".join(['python3', compile_script_path] + compile_options + [program_path])
            p1 = subprocess.run(command, cwd=test_dir,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                universal_newlines=True, timeout=config.get("TIMEOUT"), process_group=0, shell=True)
            try:
                p1.check_returncode()
            except subprocess.CalledProcessError as e:
                raise Exception(p1.stdout)
        except subprocess.TimeoutExpired as e:
            raise e

    def run_program(self, test_dir, program_path, inputs, run_options = None):
        # setup files that provide the player input
        program_name = os.path.basename(program_path).split(".")[0]
        player_data_dir_path = os.path.join(test_dir, "Player-Data", program_name)
        if len(inputs.keys()) != 0:
            # create directory for files containing inputs of players
            os.makedirs(player_data_dir_path, exist_ok=True)

            # for all players
            for player, variables in inputs.items():
                file_name = f"p-P{player}-0"
                file_path = os.path.join(player_data_dir_path, file_name)
                values = []
                for k,info in variables.items():
                    values.append(str(info["value"]))
                with open(file_path, "w") as player_file:
                    player_file.write(" ".join(values))

        program_name = os.path.basename(program_path).split(".")[0]
        absolute_player_data_prefix = os.path.join(os.path.abspath(player_data_dir_path), "p")
        return self.run_mpspdz(test_dir, program_name, absolute_player_data_prefix, run_options["port"])

    def run_mpspdz(self, test_dir, program_name, player_data_dir_path, port):
        try:
            port_args = ["-pn", str(port)]
            # emulate does not use ports
            if config.get("SUPPORTED_DSL") == "mpspdz-emulate":
                port_args = []

            p1 = subprocess.Popen([self.EXECUTION_SCRIPT_PATH, program_name, "-IF", player_data_dir_path] + port_args, cwd=test_dir,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                universal_newlines=True)
            try:
                p1.wait(timeout=config.get("EX_TIMEOUT"))
                result = p1.stdout.read().split("\n")
                checksum_line = [match for match in result if config.get("CHECKSUM") in match]
                if len(checksum_line) == 0:
                    raise Exception("No checksum found")
                # return the calculated checksum
                return checksum_line[0].split(":")[1].strip()
            except subprocess.CalledProcessError as e:
                raise Exception(p1.stdout)
        except subprocess.TimeoutExpired as e:
            raise e
        except Exception as e:
            raise Exception(f"{port}: Test run of {program_name}: Other Exception: {e}")
        finally:
            # if the process has not terminated already, kill it
            kill_process_recursive(p1.pid)
