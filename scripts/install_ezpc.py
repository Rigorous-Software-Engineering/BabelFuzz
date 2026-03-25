import subprocess
import os
import argparse

def expand_path(path):
    return  os.path.abspath(os.path.expanduser(path))

def install_ezpc(work_dir, commit_hash, name=None):
    repo_url = "https://github.com/mpc-msri/EzPC.git"
    if name != None:
        compiler_dir = os.path.join(work_dir, name)
    else:
        compiler_dir = os.path.join(work_dir, f"ezpc_{commit_hash}")
    compiler_dir_abs_path = expand_path(compiler_dir)

    # check if compiler dir already exists
    if (os.path.isdir(compiler_dir_abs_path) and len(os.listdir(compiler_dir_abs_path)) != 0):
        raise FileExistsError(f"directory {compiler_dir} already exists")
    
    subprocess.run(["git", "clone", repo_url, compiler_dir], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    # stay at latest version if commit hash is not set
    if commit_hash != None:
        subprocess.run(["git", "checkout", commit_hash], check=True, cwd=compiler_dir_abs_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    
    # patch some minor things to make ezpc work for our setup
    try:
        patch_path = os.path.join(os.path.dirname(__file__), "resources", "ezpc.patch")
        patch_command = ["git", "apply", patch_path]
        subprocess.run(patch_command, check=True, cwd=compiler_dir_abs_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except Exception:
        # ignore this.
        pass

    subprocess.run(["./setup_env_and_build.sh", "quick"], check=True, cwd=compiler_dir_abs_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def try_install(work_dir, commit_hash, name=None):
    try:
        install_ezpc(work_dir, commit_hash, name)
        print(f"Successfully installed EzPC version {commit_hash}")
    except FileExistsError:
        pass
    except Exception as e:
        print(f"Error installing EzPC version {commit_hash}: {e}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser("install_ezpc.py")
    parser.add_argument("--dir", help="Directory for storing compilers.", type=str, required=True)
    parser.add_argument("--hash", help="Commit hash of the desired compiler version.", type=str, required=True)
    parser.add_argument("--name", help="Name of the directory.", type=str, required=False)    
    args = parser.parse_args()
    
    # create working dir if it doesn't exist already
    os.makedirs(args.dir, exist_ok=True)
    try_install(args.dir, args.hash, name=args.name)