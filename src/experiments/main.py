import os
import json
import time
import random
import multiprocessing
import statistics
import signal
import sys
import psutil

from src.swarm.swarm_test import main as swarm_main
from src.swarm.swarm_test import rerun_ttb
from src.global_utils.global_utils import create_log_dirs, get_time_str, seconds_to_timeframe


def get_cpus_for_task(task_id):
    # IMPORTANT: This assignment is different depending on the used machine!
    physical_cores = psutil.cpu_count(logical=False)
    return [task_id, task_id + physical_cores]

def init_signal_handler(stop_event):
    def handler(sig, frame):
        if not stop_event.is_set():
            print("Exiting after finishing current iteration...")
            print("Interrupt again to exit immediately.")
            stop_event.set()
        else:
            sys.exit(0)
    signal.signal(signal.SIGINT, handler)

def check_if_mpspdz_installed(compiler_dir):
    compiler_dir = expand_path(compiler_dir)
    if not os.path.isdir(compiler_dir):
        raise Exception(f"No compiler found at {compiler_dir}")
    
    # check if necessary virtual machines are present
    toplevel_files = os.listdir(compiler_dir)
    for machine in ["temi-party.x", "semi2k-party.x", "semi-bin-party.x", "emulate.x"]:
        if machine not in toplevel_files:
            raise Exception(f"Compiler not installed. File {machine} not found in {compiler_dir}.")

def check_if_emp_installed(compiler_dir):
    compiler_dir = expand_path(compiler_dir)
    if not os.path.isdir(compiler_dir):
        raise Exception(f"No compiler found at {compiler_dir}")

    cmake_config_paths = [
        os.path.join(compiler_dir, "lib", "cmake", "emp-tool", "emp-tool-config.cmake"),
        os.path.join(compiler_dir, "lib64", "cmake", "emp-tool", "emp-tool-config.cmake"),
        os.path.join(compiler_dir, "cmake", "emp-tool-config.cmake"),
    ]
    if not any(os.path.isfile(p) for p in cmake_config_paths):
        raise Exception(f"EMP compiler not installed. emp-tool-config.cmake not found in {compiler_dir}.")


def get_experiment_config(config_path):
    with open(config_path, 'r') as f:
        return json.load(f)

def write_to_log(log_file, text, silent = True):
    if not silent:
        print(text)
    with open(log_file, 'a') as f:
        f.write(text)
        f.write("\n")

def store_results(res_file, results):
    try:
        with open(res_file, "w") as f:
            f.write(str(results))
    except Exception:
        pass


def log_heading(log_file, text, silent):
    write_to_log(log_file, f"\n========================= {text} =========================", silent=silent)

def log_subheading(log_file, text, silent):
    write_to_log(log_file, f"\n--------------- {text} ---------------", silent=silent)


def expand_path(path):
    return  os.path.abspath(os.path.expanduser(path))

def create_experiment_dirs(temp_dir, dir_name):
    run_dir = os.path.join(temp_dir, dir_name)
    log_dir = os.path.join(run_dir, "logs")
    ongoing_log_dir = os.path.join(log_dir, "ongoing")
    out_dir = os.path.join(run_dir, "out")
    configs_dir = os.path.join(run_dir, "configs")
    create_log_dirs(log_dir, ongoing_log_dir)
    for directory in [run_dir, out_dir, configs_dir]:
        os.makedirs(directory, exist_ok=True)
    return {
        "ONGOING_LOG_DIR": expand_path(ongoing_log_dir),
        "LOG_DIR": expand_path(log_dir),
        "TEST_DIR": expand_path(out_dir),
        "CONFIGS_DIR": expand_path(configs_dir),
    }

# TIME_TO_BUG
def prepare_time_to_bug(random_seeds, ports, experiment_config_path, swarm_config_template, temp_dir, compilers_dir, p, log_file, silent = True):
    """
    Time to Bug experiment.
    Prepares this experiment by installing the necessary compiler versions and generating inputs for the tasks (one task per random seed).
    Assumes <temp_dir> has already been created.
    returns a list of tasks of the form [(function, (arg1, arg1, ...)), ...]
    """

    experiment_start_timestamp = time.time()
    ex_config = get_experiment_config(experiment_config_path)

    log_heading(log_file, "SETUP TIME TO BUG", silent=silent)
    write_to_log(log_file, f"Started setup: {get_time_str(experiment_start_timestamp)}", silent=silent)
    write_to_log(log_file, "Experiment config:", silent=True)
    write_to_log(log_file, str(ex_config), silent=True)
    write_to_log(log_file, "\n".join([f"random_seeds: {random_seeds}", f"ports: {ports}", f"experiment_config_path: {experiment_config_path}", f"temp_dir: {temp_dir}", f"p: {p}",]), silent=silent)

    commit_before_fix = ex_config["commit_pre_fix"]
    commit_after_fix = ex_config["commit_post_fix"]
    compiler_profile = ex_config["compiler_profile"]
    test_duration = ex_config["experiment_duration"]

    # check if both required compilers have already been installed
    # todo only implemented for MP-SPDZ at the moment
    if compiler_profile == "mpspdz":
        compiler_pre_fix_dir = os.path.join(compilers_dir, f"{compiler_profile}_{commit_before_fix}")
        compiler_post_fix_dir = os.path.join(compilers_dir, f"{compiler_profile}_{commit_after_fix}")
        check_if_mpspdz_installed(compiler_pre_fix_dir)
        check_if_mpspdz_installed(compiler_post_fix_dir)
    elif compiler_profile == "emp":
        compiler_pre_fix_dir = os.path.join(compilers_dir, commit_before_fix)
        compiler_post_fix_dir = os.path.join(compilers_dir, commit_after_fix)
        check_if_emp_installed(compiler_pre_fix_dir)
        check_if_emp_installed(compiler_post_fix_dir)
    else:
        raise Exception(f"Compiler profile not supported for time-to-bug: {compiler_profile}")
    
    # directory for the individual log files
    log_dir = os.path.join(temp_dir, "logs")
    os.makedirs(log_dir, exist_ok=True)

    # prepare the arguments for the individual runs
    tasks = []
    for i, (rand_seed, port) in enumerate(zip(random_seeds, ports)):
        # create the directories for the indivisual runs
        directory = os.path.join(temp_dir, str(i))
        os.makedirs(directory, exist_ok=True)
        # create a log file for each run
        log_file = os.path.join(log_dir, f"{str(i)}.txt")
        tasks.append((time_to_bug_single, (rand_seed, port, test_duration, experiment_config_path, swarm_config_template, directory, compiler_pre_fix_dir, compiler_post_fix_dir, log_file, True)))

    # return the tasks that need to be completed for this experiment
    return tasks

def time_to_bug_single(random_seed, port, test_duration, experiment_config_path, swarm_config_template, temp_dir, comp_pre_fix_dir, comp_post_fix_dir, log_file, silent = True):
    """
    Time to Bug experiment. Only uses a single processor.
    Expects the compiler versions to be installed at <comp_pre_fix_dir> and <comp_post_fix_dir>.
    Roughly the following steps:
    - run swarm test for a fixed duration
    - rerun all miscompilations of first run. If they work now, they have indeed been caused by the bug we are interested in
    - the earliest timestamp of such a miscompilation is the "time to bug", the time the framework needs to find this particular bug.
    """
    # setup and logging

    experiment_start_timestamp = time.time()

    ex_config = get_experiment_config(experiment_config_path)

    write_to_log(log_file, f"Started: {get_time_str(experiment_start_timestamp)}", silent=silent)
    write_to_log(log_file, "Started Experiment with config:", silent=True)
    write_to_log(log_file, str(ex_config), silent=True)
    write_to_log(log_file, "\n".join([f"random_seed: {random_seed}", f"port:{port}",f"test_duration: {test_duration}",f"experiment_config_path: {experiment_config_path}",f"temp_dir: {temp_dir}"]), silent=silent)
    write_to_log(log_file, f"Process {os.getpid()} running on CPU {psutil.Process(os.getpid()).cpu_affinity()}")

    # extract some values from the experiment config
    config_overrides = ex_config["config_overrides"]
    experiment_id = ex_config["experiment_id"]
    experiment_type = ex_config["experiment_type"]
    collect_stats = ex_config["collect_stats"] if "collect_stats" in ex_config else True
    compiler_profile = ex_config["compiler_profile"]

    # create directories for swarm run
    directories_overrides_swarm = create_experiment_dirs(temp_dir, "swarm_run")
    # the swarm run uses the old compiler version
    if compiler_profile == "mpspdz":
        directories_overrides_swarm["MPSPDZ_ROOT_DIR"] =  comp_pre_fix_dir
    elif compiler_profile == "emp":
        directories_overrides_swarm["EMP_ROOT_DIR"] = comp_pre_fix_dir
    # override port so the tasks don't interfere with each other
    directories_overrides_swarm["FIRST_PORT"] = port
    # use overrides from the experiment config
    for k, v in config_overrides.items():
        swarm_config_template[k] = v
    
    # directories for the retry
    directories_retry = create_experiment_dirs(temp_dir, "retry_run")
    if compiler_profile == "mpspdz":
        directories_retry["MPSPDZ_ROOT_DIR"] =  comp_post_fix_dir
    elif compiler_profile == "emp":
        directories_retry["EMP_ROOT_DIR"] = comp_post_fix_dir
    retry_configs_dir = directories_retry["CONFIGS_DIR"]

    # start swarm run
    started_swarm_timestamp = time.time()
    # record this timestamp in the overrides for the testing processes.
    # this means that this timestamp will be recorded in all configs of the experiments.
    # therefore, for configs that cause miscompilations in the swarm run, we will have the timestamp
    #   of when we started swarm testing and the timestamp this error was discovered.
    # we can then calculate the TTB using just this config
    directories_overrides_swarm["STARTED_SWARM"] = started_swarm_timestamp
    write_to_log(log_file, f"\nSTARTED SWARM TESTING at {get_time_str(started_swarm_timestamp)} (timestamp: {started_swarm_timestamp}). Will stop in {seconds_to_timeframe(started_swarm_timestamp + test_duration - time.time())} at {get_time_str(started_swarm_timestamp + test_duration)}\n", silent=silent)
    # start swarm testing with a single processor
    # dumps all configs that reveal errors in the config directory for the reruns
    # if stats are collected or not depends on experiment config
    swarm_test_results = swarm_main(
        directories_and_overrides=directories_overrides_swarm,
        p=1, swarm_random_seed=random_seed,
        swarm_config_template=swarm_config_template,
        timeout=test_duration,
        log_file=None,
        silent=True,
        store_miscomps=retry_configs_dir,
        collect_stats=collect_stats
    )    
    swarm_stats = swarm_test_results["stats"]

    if collect_stats:
        write_to_log(log_file, f"full stats:", silent=silent)
        write_to_log(log_file, str(swarm_stats), silent=silent)

    write_to_log(log_file, f"finished swarm run. finding TTB...", silent=silent)

    # we now have the configs of all miscompilations in `retry_configs_dir`
    # we sort them by TTB in ascending order and retry them one by one using the new compiler
    # the first one to now work (successful test, no error or miscomp) is our TTB
    config_paths_ttb_asc = []
    config_files = [os.path.join(retry_configs_dir, f) for f in os.listdir(retry_configs_dir) if f.endswith(".json")]
    for file_path in config_files:
        try:
            with open(file_path, 'r') as f:
                data = json.load(f)
                # TTB is difference of the timestamp when this miscomp was discovered and when swarm testing was started
                diff = data["BUG_FOUND_TIMESTAMP"] - data["STARTED_SWARM"]
                config_paths_ttb_asc.append((file_path, diff))
        except (json.JSONDecodeError, KeyError, TypeError):
            continue

    # sort by TTB in ascending order
    config_paths_ttb_asc.sort(key=lambda x: x[1])
    config_paths_ttb_asc = [file_path for file_path, _ in config_paths_ttb_asc]

    # rerun configs
    minimum_ttb_config = rerun_ttb(config_paths_ttb_asc, directories_retry)
    if minimum_ttb_config == None:
        write_to_log(log_file, f"None of the miscompilations were fixed by the compiler update.", silent=silent)
        return (experiment_type, experiment_id, random_seed, {"ttb": -1, "swarm_stats": swarm_stats})

    # if we are here, we have a config that worked in the retry run
    ttb = -1
    config_for_earliest_ttb = {}
    with open(minimum_ttb_config, 'r') as f:
        config_for_earliest_ttb = json.load(f)
        ttb = config_for_earliest_ttb["BUG_FOUND_TIMESTAMP"] - config_for_earliest_ttb["STARTED_SWARM"]

    log_heading(log_file, "RESULT", silent=silent)
    write_to_log(log_file, f"Config for earliest ttb: {config_for_earliest_ttb}", silent=silent)
    write_to_log(log_file, f"Time to Bug: {seconds_to_timeframe(ttb)}", silent=silent)

    return (experiment_type, experiment_id, random_seed, {"ttb": ttb, "swarm_stats": swarm_stats})


def process_results_time_to_bug(results_raw):
    timings = [seed_res["ttb"] for seed, seed_res in results_raw.items()]
    timings_success = [ttb for ttb in timings if ttb != -1]
    if len(timings_success) == 0:
        result = [f"successes: {len(timings_success)} / {len(timings)}"]
    else:
        minimum = min(timings_success)
        maximum = max(timings_success)
        median = statistics.median(timings_success)
        result = [f"successes: {len(timings_success)} / {len(timings)} | min: {minimum} | median: {median} | max: {maximum}"]

    stats_sum = None
    for seed, seed_stats in results_raw.items():
        for dsl, stats_by_dsl in seed_stats["swarm_stats"].items():
            if stats_sum == None:
                stats_sum = stats_by_dsl
            else:
                for s,r in stats_by_dsl.items():
                    stats_sum[s] += r
    result.append("swarm stats:")
    for stat, res in stats_sum.items():
        result.append(f"\t{stat}: {res}")

    return result


def process_results(ex_type, res):
    if ex_type == "time-to-bug":
        return process_results_time_to_bug(res)

# starts the actual task
# limits the process to a single physical core
# puts respective events with results or error messages in the event_queue
def run_experiment(task_id, task, event_queue, stop_event):
    func, args = task
    task_name = task
    try:
        task_name = args[3]
    except Exception:
        pass
    try:
        # assign a single cpu core to this task
        ids = get_cpus_for_task(task_id)
        process = psutil.Process(os.getpid())
        process.cpu_affinity(ids)

        # execute task
        event_queue.put({"event": "success", "task": task_name, "body": func(*args)})
    except Exception as e:
        event_queue.put({"event": "error", "task": task_name, "message": e})

def print_experiment_overview(event_queue, ex_start, num_tasks, all_events):
    while not event_queue.empty():
        event = event_queue.get()
        all_events.append(event)
    
    # clear console
    print("\033[H\033[J", end="")
    print(f"started: {get_time_str(ex_start)}")
    print(f"tasks finished: {len(all_events)}/{num_tasks}")
    print(f"successes: {len([s for s in all_events if s['event'] == 'success'])}")
    print(f"errors: {len([s for s in all_events if s['event'] == 'error'])}")
    return all_events

def process_and_print_results(results, log_file, silent):
    experiment_results = {}
    errors = []
    for r in results:
        if r["event"] == "error":
            task = r["task"]
            error_message = r["message"]
            errors.append(f"Error in task {task}: {error_message}")
        elif r["event"] == "success":
            ex_type, ex_id, rand_seed, result = r["body"]
            if ex_type not in experiment_results:
                experiment_results[ex_type] = {}
            if ex_id not in experiment_results[ex_type]:
                experiment_results[ex_type][ex_id] = {}
            experiment_results[ex_type][ex_id][rand_seed] = result

    log_heading(log_file, f"RESULTS AS OF {get_time_str(time.time())}", silent)

    if len(errors) > 0:
        log_subheading(log_file, "ERRORS", silent)
        for e in errors:
            write_to_log(log_file, f"\t{str(e)}", silent)    

    log_subheading(log_file, "RESULTS", silent)

    write_to_log(log_file, "raw results:", silent)
    write_to_log(log_file, "---------------------------", silent)
    write_to_log(log_file, str(experiment_results), silent)
    # write_to_log(log_file, "---------------------------", silent)
    # write_to_log(log_file, "pretty print:", silent)
    # write_to_log(log_file, "---------------------------", silent)
    # for ex_type, type_res in experiment_results.items():
    #     write_to_log(log_file, f"{ex_type}:", silent)
    #     for ex_id, id_res in type_res.items():
    #         write_to_log(log_file, f"\t{ex_id}:", silent)
    #         for seed, res in id_res.items():
    #             write_to_log(log_file, f"\t\tseed {seed}: {res}", silent)
    write_to_log(log_file, "---------------------------", silent)
    write_to_log(log_file, "processed results:", silent)
    write_to_log(log_file, "---------------------------", silent)
    for ex_type, type_res in experiment_results.items():
        write_to_log(log_file, f"{ex_type}:", silent)
        for ex_id, id_res in type_res.items():
            write_to_log(log_file, f"\t{ex_id}:", silent)
            processed_result = process_results(ex_type, id_res)
            for pr in processed_result:
                write_to_log(log_file, f"\t\t{pr}", silent)
    write_to_log(log_file, "---------------------------", silent)


def main(experiment_config_path, swarm_config_template_path, temp_dir, log_dir, p, random_seed, compilers_dir):
    """
    Starts experiments.
    uses <p> processors to run experiments in parallel. Each experiment only uses a single processor.
    all files and logs are stored in <temp_dir>.
    uses the provided <random_seed> to generate the seeds for the experiments.
    """
    os.makedirs(temp_dir, exist_ok=True)
    os.makedirs(log_dir, exist_ok=True)
    ex_start = time.time()
    ex_start_str = get_time_str(ex_start)
    log_file = os.path.join(log_dir, f"ex_log_{ex_start_str}.txt")
    intermediate_results_file = os.path.join(log_dir, f"ex_intermediate_results_{ex_start_str}.txt")
    
    log_heading(log_file, f"STARTING EXPERIMENTS AT {ex_start_str}", False)
    write_to_log(log_file, f"processes: {p}", False)
    write_to_log(log_file, f"Random Seed: {random_seed}", False)

    # directory to store all intermediary logs, programs etc
    ex_dir = os.path.join(temp_dir, ex_start_str)
    os.makedirs(ex_dir)
    # directory to store all compilers the experiments need
    if compilers_dir != None:
        os.makedirs(compilers_dir, exist_ok=True)
    
    # we need to give each task a unique port to prevent the processes from interfering with each other
    first_port = 6000
    tasks = []

    # get config template for swarm testing
    # certain values will be overridden by experiment configs
    swarm_config_template = get_experiment_config(swarm_config_template_path)

    config_paths = []
    if os.path.isfile(experiment_config_path):
        config_paths.append(experiment_config_path)
    else:
        for root, _subdirs, files in os.walk(experiment_config_path):
            config_paths += [os.path.join(root, f) for f in files if ".json" in f]

    write_to_log(log_file, f"Preparing tasks for {len(config_paths)} experiments.", False)

    # log swarm config and experiments config. Allows experiments to be reproducible given only the log and the framework version
    log_heading(log_file, f"SWARM CONFIG", True)
    write_to_log(log_file, str(swarm_config_template), True)
    log_heading(log_file, f"EXPERIMENT CONFIGS", True)
    for conf_path in config_paths:
        ex_config = get_experiment_config(conf_path)
        write_to_log(log_file, str(ex_config), True)

    for conf_path in config_paths:
        # load experiment config
        ex_config = get_experiment_config(conf_path)
        experiment_type = ex_config["experiment_type"]
        experiment_id = ex_config["experiment_id"]
        experiment_repeats = ex_config["experiment_repeats"]

        # create new temp directory for this experiment
        experiment_temp_dir = os.path.join(ex_dir, experiment_id)
        os.makedirs(experiment_temp_dir, exist_ok=True)

        # repeat experiments with `experiment_repeats` random seeds
        ex_random = random.Random(random_seed)
        seeds = [ex_random.randint(0, 4242424242) for _ in range(experiment_repeats)]
        # two ports per task. E.g. MP-SPDZ requires two process for each 2PC run, each with its own port
        ports = [first_port + (i * 2) for i in range(experiment_repeats)]
        # update first_port so next experiment config also gets free ports
        first_port = ports[-1] + 2

        # get the experiment-specific tasks
        try:
            if experiment_type == "time-to-bug":
                tasks += prepare_time_to_bug(seeds, ports, conf_path, swarm_config_template, experiment_temp_dir, compilers_dir, p, log_file, silent=True)
            else:
                write_to_log(log_file, f"Error for experiment {conf_path}: {experiment_type} not supported", False)
        except Exception as e:
            write_to_log(log_file, f"Couldn't prepare tasks for {config_paths}: {e}")
            continue
    
    # check if we have enough cores.
    # Because physical cores are assigned to tasks based on their ID, this ensures that we don't run two tasks that use the same core
    if len(tasks) > psutil.cpu_count(logical=False):
        raise Exception("Please only start less than (or equal the amount of) tasks than you have physical cores available!")

    write_to_log(log_file, f"Prepared {len(tasks)} tasks. Starting Pool", False)

    res = []
    with multiprocessing.Manager() as manager:
        event_queue = manager.Queue()
        stop_event = manager.Event()
        init_signal_handler(stop_event)
        with multiprocessing.Pool(processes=p) as pool:
            tasks_managed = [(i, task, event_queue, stop_event) for i, task in enumerate(tasks)]
            pool.starmap_async(run_experiment, tasks_managed)

            counter = 0
            last_res_length = 0
            # print overview every second
            while not stop_event.is_set():
                # print overview based on events.
                res = print_experiment_overview(event_queue, ex_start, len(tasks_managed), res)

                if len(res) == len(tasks_managed):
                    stop_event.set()
                    break

                # process and log results every 30 minutes
                if counter >= 1800 and len(res) > last_res_length:
                    try:
                        process_and_print_results(res, log_file, True)
                    except Exception as e:
                        write_to_log(log_file, f"Error: Couldn't process intermediate results: {e}")
                    counter = 0
                    last_res_length = len(res)
                
                if len(res) > last_res_length:
                    store_results(intermediate_results_file, res)

                # sleep a second before getting the next batch of events
                time.sleep(1)
                counter += 1

    write_to_log(log_file, f"Received final results...", False)
    try:
        write_to_log(log_file, "=================================================", True)
        write_to_log(log_file, str(res), True)
        write_to_log(log_file, "=================================================", True)
        store_results(intermediate_results_file, res)
    except Exception as e:
        write_to_log(log_file, f"Error: Couldn't print/store raw results: {e}")
    try:
        process_and_print_results(res, log_file, False)
    except Exception as e:
        write_to_log(log_file, f"Error: Couldn't process results: {e}")