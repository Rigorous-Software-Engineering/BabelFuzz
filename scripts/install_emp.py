# adapted from the official install script for EMP Toolkit
#   https://github.com/emp-toolkit/emp-readme/blob/master/scripts/install.py
# here we can specify the commit hash of the individual components

import subprocess
import os
import json
import shutil

install_template = None

def get_experiment_config(config_path):
	with open(config_path, 'r') as f:
		return json.load(f)

def expand_path(path):
	return os.path.abspath(os.path.expanduser(path))

def normalize_version_tag(value):
	if value is None:
		return None
	return str(value)

def get_emp_versions_from_config(ex_config):
	versions = []
	if "emp_versions" in ex_config:
		versions.extend(ex_config["emp_versions"] or [])
	return versions

def install_emp_version(work_dir, tool_hash, ot_hash, sh2pc_hash, p, name=None):
	tool_hash = normalize_version_tag(tool_hash)
	ot_hash = normalize_version_tag(ot_hash)
	sh2pc_hash = normalize_version_tag(sh2pc_hash)
	if tool_hash is None:
		raise ValueError("EMP tool version must be specified")
	if ot_hash is None or sh2pc_hash is None:
		raise ValueError("EMP OT and SH2PC versions must be specified")

	install_prefix = os.path.join(work_dir, name) if name else os.path.join(work_dir, tool_hash)
	os.makedirs(install_prefix, exist_ok=True)

	def is_component_installed(component_name):
		cmake_paths = [
			os.path.join(install_prefix, "lib", "cmake", component_name, f"{component_name}-config.cmake"),
			os.path.join(install_prefix, "lib64", "cmake", component_name, f"{component_name}-config.cmake"),
			os.path.join(install_prefix, "cmake", f"{component_name}-config.cmake"),
		]
		return any(os.path.isfile(p) for p in cmake_paths)

	for repo, commit in [("emp-tool", tool_hash), ("emp-ot", ot_hash), ("emp-sh2pc", sh2pc_hash)]:
		if is_component_installed(repo):
			continue
		repo_dir = os.path.join(work_dir, f"{repo}_{commit}")
		if not os.path.isdir(repo_dir) or len(os.listdir(repo_dir)) == 0:
			subprocess.run(["git", "clone", f"https://github.com/emp-toolkit/{repo}.git", repo_dir], cwd=work_dir, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
		else:
			subprocess.run(["git", "-C", repo_dir, "fetch", "--all"], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
		subprocess.run(["git", "-C", repo_dir, "checkout", commit], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

		build_dir = os.path.join(repo_dir, "build")
		if os.path.isdir(build_dir):
			shutil.rmtree(build_dir)

		cmake_configure = [
			"cmake", "-S", repo_dir, "-B", build_dir,
			f"-DCMAKE_INSTALL_PREFIX={install_prefix}",
			f"-DCMAKE_PREFIX_PATH={install_prefix}",
		]
		subprocess.run(cmake_configure, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
		subprocess.run(["cmake", "--build", build_dir, "--parallel", str(p)], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
		subprocess.run(["cmake", "--install", build_dir, "--prefix", install_prefix], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

		if not is_component_installed(repo):
			raise RuntimeError(f"{repo} install did not place cmake config under {install_prefix}")

import argparse
parser = argparse.ArgumentParser()
parser.add_argument('--dir', type=str, required=True)
parser.add_argument('--tool', nargs='?', const='master')
parser.add_argument('--ot', nargs='?', const='master')
parser.add_argument('--sh2pc', nargs='?', const='master')
parser.add_argument('--p', nargs='?', required=False, default=1)
parser.add_argument('--experiment_configs', type=str, required=False)
parser.add_argument('--name', type=str, required=False)
args = parser.parse_args()

if not ((args.experiment_configs is None) ^ (args.tool is None and args.ot is None and args.sh2pc is None)):
	raise Exception("Either specify only tool/ot/sh2pc or only experiment_configs")

# create working dir if it doesn't exist already
os.makedirs(args.dir, exist_ok=True)

if args.experiment_configs is None:
	install_emp_version(args.dir, args.tool, args.ot, args.sh2pc, args.p, name=args.name)
else:
	config_paths = []
	configs_path = expand_path(args.experiment_configs)
	if os.path.isfile(configs_path):
		config_paths.append(configs_path)
	else:
		for root, _subdirs, files in os.walk(configs_path):
			config_paths += [os.path.join(root, f) for f in files if f.endswith(".json")]

	versions_seen = set()
	for conf_path in config_paths:
		ex_config = get_experiment_config(conf_path)
		for entry in get_emp_versions_from_config(ex_config):
			tool_hash = entry.get("tool")
			ot_hash = entry.get("ot")
			sh2pc_hash = entry.get("sh2pc")
			key = (
				normalize_version_tag(tool_hash),
				normalize_version_tag(ot_hash),
				normalize_version_tag(sh2pc_hash),
			)
			if key in versions_seen:
				continue
			versions_seen.add(key)
			install_emp_version(args.dir, tool_hash, ot_hash, sh2pc_hash, args.p)
		