from abc import ABC, abstractmethod
from src.global_utils import config
import time

# interface for compiler
class Compiler(ABC):
    COMPILER_ROOT_DIR = None

    def __init__(self, COMPILER_ROOT_DIR):
        self.COMPILER_ROOT_DIR = COMPILER_ROOT_DIR

    @abstractmethod
    def compile(self, test_dir, program_path):
        """Compile the program at `program_path` and store compilation results in the directory `test_dir`"""
        raise NotImplementedError

    @abstractmethod
    def run_program(self, test_dir, program_path, inputs, run_options = None):
        """Run the program at `program_path` using the provided `inputs` and the compilation artifacts in `test_dir` and return the result."""
        raise NotImplementedError

    def run_program_with_retry(self, test_dir, program_path, inputs, run_options = None):
        """Retry `run_program` if an error occurs. Amount of retries is specified by the `RUN_RETRIES` field in the config."""
        counter = 0
        retries = config.get("RUN_RETRIES") + 1
        for _ in range(retries):
            try:
                return self.run_program(test_dir, program_path, inputs, run_options)
            except Exception as e:
                counter += 1
                if counter >= retries:
                    raise e
