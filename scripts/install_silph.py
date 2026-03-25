import subprocess
import os
import argparse

def expand_path(path):
    return  os.path.abspath(os.path.expanduser(path))

def install_kahypar(work_dir, p):
    repo_url = "https://github.com/kahypar/kahypar.git"
    kahypar_dir = expand_path(os.path.join(work_dir, "kahypar"))
    if (os.path.isdir(kahypar_dir) and len(os.listdir(kahypar_dir)) != 0):
        # kahypar already installed
        return
    
    subprocess.run(["git", "clone", "--depth=1", "--recursive", repo_url, kahypar_dir], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    subprocess.run(["mkdir", "build"], check=True, cwd=kahypar_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    kahypar_build_dir = os.path.join(kahypar_dir, "build")
    subprocess.run(["cmake", "..", "-DCMAKE_BUILD_TYPE=RELEASE"], check=True, cwd=kahypar_build_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    subprocess.run(["make", "-j", f"{p}"], check=True, cwd=kahypar_build_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

def try_patch(compiler_dir_abs_path, patch_name):
    try:
        patch_path = os.path.join(os.path.dirname(__file__), "resources", patch_name)
        patch_command = ["git", "apply", patch_path]
        subprocess.run(patch_command, check=True, cwd=compiler_dir_abs_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except Exception:
        # ignore this.
        pass

def install_silph(work_dir, commit_hash, name=None):
    repo_url = "https://github.com/circify/circ.git"
    if name != None:
        compiler_dir = os.path.join(work_dir, name)
    else:
        compiler_dir = os.path.join(work_dir, f"circ_{commit_hash}")
    compiler_dir_abs_path = expand_path(compiler_dir)

    # check if compiler dir already exists
    if (os.path.isdir(compiler_dir_abs_path) and len(os.listdir(compiler_dir_abs_path)) != 0):
        raise FileExistsError(f"directory {compiler_dir} already exists")
    
    subprocess.run(["git", "clone", repo_url, compiler_dir], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    # stay at latest version if commit hash is not set
    if commit_hash != None:
        subprocess.run(["git", "checkout", commit_hash], check=True, cwd=compiler_dir_abs_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    
    # patch some minor things to make silph work for our setup
    try_patch(compiler_dir_abs_path, "silph.patch")
    try_patch(compiler_dir_abs_path, "silph_tests.patch")
    
    # make tests dir. build fails otherwise.
    os.makedirs(os.path.join(compiler_dir, "scripts", "aby_tests", "tests"))

    # build process as described in the snapshot repo https://github.com/edwjchen/Silph
    subprocess.run(["python3", "driver.py", "-F", "aby", "c", "lp"], check=True, cwd=compiler_dir_abs_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    subprocess.run(["python3", "driver.py", "-b"], check=True, cwd=compiler_dir_abs_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def try_install(work_dir, commit_hash, name=None):
    try:
        install_silph(work_dir, commit_hash, name)
        print(f"Successfully installed Silph version {commit_hash}")
    except FileExistsError:
        pass
    except Exception as e:
        print(f"Error installing Silph version {commit_hash}: {e}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser("install_ezpc.py")
    parser.add_argument("--dir", help="Directory for storing compilers.", type=str, required=True)
    parser.add_argument("-p", help="Number of possible parallel jobs.", type=int, required=False, default=1)
    parser.add_argument("--hash", help="Commit hash of the desired compiler version.", type=str, required=True)
    parser.add_argument("--name", help="Name of the directory.", type=str, required=False)    
    args = parser.parse_args()
    
    # create working dir if it doesn't exist already
    os.makedirs(args.dir, exist_ok=True)
    install_kahypar(args.dir, args.p)
    try_install(args.dir, args.hash, name=args.name)