import subprocess
import os
import argparse
import json

mp_spdz_emulate_script = """#!/bin/bash

dir="$(dirname $0)"
SPDZROOT="$dir/.."
. "$dir"/run-common.sh
prog=${1%.sch}
prog=${prog##*/}
shift
mkdir logs 2> /dev/null
$prefix "$dir"/../emulate.x $prog $* 2>&1 | tee logs/emulate-$prog"""

def get_experiment_config(config_path):
    with open(config_path, 'r') as f:
        return json.load(f)

def expand_path(path):
    return  os.path.abspath(os.path.expanduser(path))

def checkout_and_make_mpspdz(work_dir, commit_hash, p, name=None):
    repo_url = "https://github.com/data61/MP-SPDZ.git"
    if name != None:
        compiler_dir = os.path.join(work_dir, name)
    else:
        compiler_dir = os.path.join(work_dir, f"mpspdz_{commit_hash}")
    compiler_dir_abs_path = expand_path(compiler_dir)

    # check if compiler dir already exists
    if (os.path.isdir(compiler_dir_abs_path) and len(os.listdir(compiler_dir_abs_path)) != 0):
        raise FileExistsError(f"directory {compiler_dir} already exists")
    
    subprocess.run(["git", "clone", repo_url, compiler_dir], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    # stay at latest version if commit hash is not set
    if commit_hash != None:
        subprocess.run(["git", "checkout", commit_hash], check=True, cwd=compiler_dir_abs_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    
    # try to make either way
    # some older versions of MP-SPDZ need mpir installed locally
    try:
        subprocess.run(["make", "mpir", "-j", str(p)], check=True, cwd=compiler_dir_abs_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except Exception:
        pass
    
    # make virtual machines
    features = ["temi-party.x", "semi2k-party.x", "semi-bin-party.x", "emulate.x"]
    subprocess.run(["make"] + features + ["-j", str(p)], check=True, cwd=compiler_dir_abs_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    # patches

    # overwrite emulate script so it also works from outside the MP-SPDZ directory
    emulate_script_path = os.path.join(compiler_dir_abs_path, "Scripts", "emulate.sh")
    try:
        with open(emulate_script_path, 'w') as f:
            f.write(mp_spdz_emulate_script)
    except Exception as e:
        raise Exception(f"Error while overwriting {emulate_script_path}: {e}")

    # in some older versions, compilation artifacts are written to the MP-SPDZ directory instead of the current working dir.
    # we patch those older versions so it works as expected by the framework.
    # starting from this commit, it works as expected:
    target_commit = "6cc3fccef0904764364eb8e285519cd34028f325"
    # check if this commit is an ancestor of the currently checked out version.
    # if grep throws an error, we try to apply the patch
    command = f"git rev-list '{commit_hash}' | grep '{target_commit}'"
    try:
        subprocess.run(command, check=True, cwd=compiler_dir_abs_path, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except Exception:
        # this means the commit where our desired functionality was implemented is not an ancestor of this version
        # so we have to apply the patch
        try:
            patch_path = os.path.join(os.path.dirname(__file__), "resources", "program_py.patch")
            patch_command = ["git", "apply", patch_path]
            subprocess.run(patch_command, check=True, cwd=compiler_dir_abs_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except Exception:
            # ignore this.
            # could be that the patch was already applied when preparing an earlier task, which would also raise an exception.
            pass

        # apply another patch that fixes a bug for binary compilation in older versions of MP-SPDZ
        try:
            patch_path = os.path.join(os.path.dirname(__file__), "resources", "types_py.patch")
            patch_command = ["git", "apply", patch_path]
            subprocess.run(patch_command, check=True, cwd=compiler_dir_abs_path, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except Exception:
            pass


def try_install(work_dir, commit_hash, p, name=None):
    try:
        checkout_and_make_mpspdz(work_dir, commit_hash, p, name)
        print(f"Successfully installed MP-SPDZ version {commit_hash}")
    except FileExistsError:
        pass
    except Exception as e:
        print(f"Error installing MP-SPDZ version {commit_hash}: {e}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser("install_mpspdz.py")
    parser.add_argument("--dir", help="Directory for storing compilers.", type=str, required=True)
    parser.add_argument("-p", help="Number of possible parallel jobs.", type=int, required=False, default=1)
    parser.add_argument("--hash", help="Commit hash of the desired compiler version.", type=str, required=False)
    parser.add_argument("--name", help="Name of the directory.", type=str, required=False)
    parser.add_argument("--experiment_configs", help="Experiment config file (or directory containing configs) specifying the required compiler versions.", type=str, required=False)
    
    args = parser.parse_args()
    if not ((args.hash == None) ^ (args.experiment_configs == None)):
        raise Exception("Either specify only `hash` or only `experiment_configs`")
    
    # create working dir if it doesn't exist already
    os.makedirs(args.dir, exist_ok=True)

    if args.hash != None:
        # if a hash is specified, install a single compiler version
        try_install(args.dir, args.hash, args.p, name=args.name)
    else:
        # traverse all configs in a given directory
        config_paths = []
        if os.path.isfile(args.experiment_configs):
            config_paths.append(args.experiment_configs)
        else:
            for root, _subdirs, files in os.walk(args.experiment_configs):
                config_paths += [os.path.join(root, f) for f in files if ".json" in f]

        for conf_path in config_paths:
            # load experiment config
            ex_config = get_experiment_config(conf_path)
            commit_before_fix = ex_config["commit_pre_fix"]
            commit_after_fix = ex_config["commit_post_fix"]

            for commit_hash in [commit_before_fix, commit_after_fix]:
                try_install(args.dir, commit_hash, args.p)
