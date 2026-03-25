# local directories


LOCAL_MPSPDZ_ROOT_DIR="/home/compilers/MP-SPDZ"
LOCAL_EMP_ROOT_DIR="/home/compilers/emp"
LOCAL_SILPH_ROOT_DIR="/home/compilers/circ"
LOCAL_EZPC_ROOT_DIR="/home/compilers/EzPC/EzPC/EzPC"
LOCAL_OUT_DIR="/home/out"
LOCAL_LOG_DIR="/home/logs" # where logs of runs that result in errors are stored
LOCAL_ONGOING_LOG_DIR="/home/logs/ongoing" # where temporary logs of currently ongoing runs are stored
LOCAL_CONFIG_DIR="/home/configs" # where temporary configs of currently ongoing runs are stored

export LOCAL_SCRIPT_ARGS="--mpspdz_root_dir ${LOCAL_MPSPDZ_ROOT_DIR} --emp_root_dir ${LOCAL_EMP_ROOT_DIR} --silph_root_dir ${LOCAL_SILPH_ROOT_DIR} --ezpc_root_dir ${LOCAL_EZPC_ROOT_DIR} --out_dir ${LOCAL_OUT_DIR} --temp_log_dir=$LOCAL_ONGOING_LOG_DIR --log_dir $LOCAL_LOG_DIR --configs_dir $LOCAL_CONFIG_DIR"
export EXECUTION_SCRIPT="driver.py"
