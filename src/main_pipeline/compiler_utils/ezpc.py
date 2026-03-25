import os
import subprocess

from .compiler_interface import Compiler
from src.global_utils import config
from .utils import kill_process_recursive

class EzPCCompiler(Compiler):

    def __init__(self, COMPILER_ROOT_DIR):
        super().__init__(COMPILER_ROOT_DIR)

    def compile(self, test_dir, program_path, compile_options):
        program_name = os.path.basename(program_path).split(".")[0]
        program_dir = os.path.dirname(program_path)
        compile_to_cpp_script = os.path.join(self.COMPILER_ROOT_DIR, "ezpc.sh")
        cpp_filename = os.path.join(program_dir, program_name, program_name)
        compile_to_executable_script = os.path.join(self.COMPILER_ROOT_DIR, "compile_aby.sh")

        try:
            command = f"eval `opam config env`; {compile_to_cpp_script} {program_path} --bitlen 32 --o_prefix {cpp_filename}"
            command2 = [compile_to_executable_script, f"{cpp_filename}0.cpp"]

            p1 = subprocess.run(command, cwd=test_dir,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                universal_newlines=True, timeout=config.get("TIMEOUT"), process_group=0, shell=True)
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

            inputs_strings = [[], []]
            # for all players
            for i, (player, variables) in enumerate(inputs.items()):
                inp_str = []
                for k,info in variables.items():
                    inputs_strings[i].append(str(info["value"]))
                    # public values have to be input by both players
                    if not info["isSecret"]:
                        inputs_strings[(i + 1) % 2].append(str(info["value"]))
            inputs_strings = [" ".join(inp_str) + "\n" for inp_str in inputs_strings]

        return self.run_ezpc(test_dir, program_name, run_options["port"], inputs_strings)

    def run_processes(self, command_p0, command_p1, test_dir, inputs_strings, config):
        p0 = None
        p1 = None
        try:
            p0 = subprocess.Popen(
                command_p0, cwd=test_dir, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            
            # inputs for p0
            p0.stdin.write(inputs_strings[0].encode())
            p0.stdin.close()

            p1 = subprocess.Popen(
                command_p1, cwd=test_dir, stdin=subprocess.PIPE,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE)

            # inputs for p1
            p1.stdin.write(inputs_strings[1].encode())
            p1.stdin.close()

            timeout = config.get("EX_TIMEOUT")
            small_timeout = 3

            # if we have a comparatively long timeout
            if timeout > small_timeout:
                timeout = timeout - small_timeout
                # wait for a short time. If p1 finishes, return the result.
                # else it crashed.
                #   note that (at the time) this happens frequently.
                #   due to unfixed errors in ezpc, we frequently get very large values, which cause segfaults in either p1 or p0.
                #   the problem is that the other party hangs in this case.
                #   we therefore check their status after a few seconds. If both are still running, we wait longer.
                try:
                    p1.wait(small_timeout)
                    if p1.returncode >= 0:
                        return p1.stdout.read().decode()
                    else:
                        raise Exception("Error during execution: p1 crashed.")
                except subprocess.TimeoutExpired:
                    pass
                
                # if we are here, this means p1 is still running.
                # we now check if p0 has crashed in the meantime.
                # it often happens that one of the two processes crashes and the other hangs.
                p0_return = p0.poll()
                # if p0 stopped
                if p0_return != None:
                    # if p0 succeeded, return the result
                    if p0_return >= 0:
                        return p0.stdout.read().decode()
                    else:
                        raise Exception("Error during execution: p0 crashed.")                
                # if we are here, both processes are still running. wait for the remaining timeout
            
            # wait until processes are done
            p1.wait(timeout=timeout)
            # check if run was successful. If p1 exited, p0 should have as well
            if p1.returncode < 0:
                raise Exception("Error during execution: p1 crashed.")
            res = p1.stdout.read().decode()
            return res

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

    def run_ezpc(self, test_dir, program_name, port, inputs_strings):
        bin_path = os.path.join(test_dir, f"{program_name}0")

        command_p0 = [bin_path, "-r", "0", "-p", str(port)]
        command_p1 = [bin_path, "-r", "1", "-p", str(port)]

        output = self.run_processes(command_p0, command_p1, test_dir, inputs_strings, config)

        result = [r for r in output.split("\n") if r != ""]
        checksum_line = [match for match in result if config.get("CHECKSUM") in match]
        if len(checksum_line) == 0:
            raise Exception("No checksum found")
        # return the calculated checksum
        result = f"[{', '.join(result[result.index(checksum_line[0])+1:])}]"
        return result
