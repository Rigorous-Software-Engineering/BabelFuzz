import os
import subprocess

from .compiler_interface import Compiler
from src.global_utils import config
from .utils import kill_process_recursive

class SilphCompiler(Compiler):

    def __init__(self, COMPILER_ROOT_DIR):
        super().__init__(COMPILER_ROOT_DIR)

    def compile(self, test_dir, program_path, compile_options):
        try:
            # create the directories silph expects
            os.makedirs(os.path.join(test_dir, "scripts", "aby_tests", "tests"), exist_ok=True)
            # execution environment has to contain rust-specific variable
            environment = dict(os.environ, CARGO_MANIFEST_DIR=self.COMPILER_ROOT_DIR)
            build_command = [os.path.join(self.COMPILER_ROOT_DIR, "target", "release", "examples", "circ"), "--parties", "2", program_path, "mpc"]
            # add compile options
            for op in compile_options:
                op_individual = op.split(" ")
                for o_i in op_individual:
                    build_command.append(o_i.replace("\"", ""))

            process = subprocess.run(
                build_command, cwd=test_dir, env=environment,
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                timeout=config.get("TIMEOUT")
            )
            try:
                process.check_returncode()
            except subprocess.CalledProcessError as e:
                raise Exception(process.stdout)
        except subprocess.TimeoutExpired as e:
            raise e
    
    def run_program(self, test_dir, program_path, inputs, run_options = None):
        program_name = os.path.basename(program_path).split(".")[0]
        player_data_dir_path = os.path.join(test_dir, "data")
        file_path = os.path.join(player_data_dir_path, "inputs.txt")

        # create directory for files containing inputs of players
        os.makedirs(player_data_dir_path, exist_ok=True)
        values = []
        for _player, variables in inputs.items():
            for k,info in variables.items():
                # silph can't deal with underscores in param names
                values.append(f"param{k.replace('_', '')} {info['value']}")
        with open(file_path, "w") as player_file:
            player_file.write("\n".join(values))

        return self.run_silph(test_dir, program_name, run_options["port"], file_path)
    

    def run_processes(self, command_p0, command_p1, test_dir, config):
        p0 = None
        p1 = None
        try:
            
            p0 = subprocess.Popen(command_p0, cwd=test_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            p1 = subprocess.Popen(command_p1, cwd=test_dir, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        
            timeout = config.get("EX_TIMEOUT")
            small_timeout = 3

            # if we have a comparatively long timeout
            if timeout > small_timeout:
                timeout = timeout - small_timeout
                # wait for a short time. If p1 finishes, return the result.
                # else it crashed.
                try:
                    p1.wait(small_timeout)
                    if p1.returncode >= 0:
                        p0.wait(timeout=timeout)
                        return p1.stdout.read().decode()
                    else:
                        raise Exception("Error during execution: p1 crashed.")
                except subprocess.TimeoutExpired:
                    pass
                
                # if we are here, this means p1 is still running.
                # we now check if p0 has crashed in the meantime.
                p0_return = p0.poll()
                # if p0 stopped
                if p0_return != None:
                    # if p0 succeeded, return the result
                    if p0_return >= 0:
                        p1.wait(timeout=timeout)
                        return p0.stdout.read().decode()
                    else:
                        raise Exception("Error during execution: p0 crashed.")                
                # if we are here, both processes are still running. wait for the remaining timeout
            
            # wait until processes are done
            p1.wait(timeout=timeout)
            # check if run was successful. If p1 exited, p0 should have as well
            if p1.returncode < 0:
                raise Exception("Error during execution: p1 crashed.")
            return p1.stdout.read().decode()

        except subprocess.TimeoutExpired as e:
            raise e
        finally:
            # kill processes if they have not stopped yet
            try:
                kill_process_recursive(p0.pid)
            except Exception:
                pass
            try:
                kill_process_recursive(p1.pid)
            except Exception:
                pass

    def run_silph(self, test_dir, program_name, port, input_file_path):
        aby_interpreter_path = f"{self.COMPILER_ROOT_DIR}/../ABY/build/bin/aby_interpreter"
        build_path = f"{test_dir}/scripts/aby_tests/tests/{program_name}_c"
        server_cmd = [aby_interpreter_path, "-m", "mpc", "-p", f"{port}", "-f", build_path, "-t", input_file_path, "-r", "0"]
        client_cmd = [aby_interpreter_path, "-m", "mpc", "-p", f"{port}", "-f", build_path, "-t", input_file_path, "-r", "1"]

        result = self.run_processes(server_cmd, client_cmd, test_dir, config)
        # result = self.run_processes(" ".join(server_cmd), " ".join(client_cmd), test_dir, config)
        result_list = result.split("\n")
        # for silph we return the sum of all visible variables at the end of the program
        checksum_line = [match for match in result_list if match.isdigit() or match.lstrip('-').isdigit()]
        if len(checksum_line) == 0:
            raise Exception("No checksum found")
        if len(checksum_line) != 1:
            raise Exception(f"Error: {result}")
        # return the calculated checksum
        return checksum_line[0].strip()

