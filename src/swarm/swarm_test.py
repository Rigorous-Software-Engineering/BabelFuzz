import os
import signal
import sys
import random
from multiprocessing import Pool, Manager, cpu_count
import copy
import traceback
import time
from math import floor
import threading
import queue
import json

from src.main_pipeline import main as main_pipeline
from src.global_utils import config
from src.global_utils.global_utils import print_stats_table, get_time_str

stop = False

def init_signal_handler(stop_event):
    def handler(sig, frame):
        if not stop_event.is_set():
            print("Exiting after finishing current iteration...")
            print("Interrupt again to exit immediately.")
            stop_event.set()
        else:
            sys.exit(0)
    signal.signal(signal.SIGINT, handler)

def expand_path(path):
    return  os.path.abspath(os.path.expanduser(path))

def write_to_log(log_file, text):
    with open(log_file, 'a') as f:
        f.write(text + "\n")

def get_main_processes(p):
    # take 95% of processors so the system remains usable
    max_workers = floor(cpu_count() * 0.95) or 1
    if p == -1:
        # per default, take all workers
        return max(max_workers, 1)
    elif p > max_workers:
        return max_workers
    elif p <= 0:
        raise Exception("invalid number of processes")
    else:
        return p

# SWARM TESTING
# overview:
# `main` sets everything up and either calls `start_runs_single_processor` or `start_runs_multiprocessing` (depending on the number of available processors).
# Those two continuously call `run`, which creates a new random config and starts the main testing pipeline.
# `run` returns the result as an event to a queue managed by either `start_runs_single_processor` or `start_runs_multiprocessing`.
# `process_events` extracts the necessary information for collecting stats and displays an overview.
# note that `start_runs_multiprocessing` calls `process_events` every second (because it displays an overview),
# while `start_runs_single_processor` only calls it once at the end (because we only have one processor, which is busy doing the actual testing)

def main(directories_and_overrides, p, swarm_random_seed, swarm_config_template, log_file=None, timeout=-1, silent = False, store_miscomps=None, collect_stats=True):
    """
    Start swarm testing.
    `p` processes continually generate new random configs and start the main test procedure.
    Either interrupt via Ctrl-C or provide a timeout (in seconds) after which the processes are terminated.
    Continually prints stats about the running processes (except if we only have one process available).
    `store_miscomps`: if not None, store configs that cause miscompilations in the specified dir. This directory must already exist.
    `collect_stats`: if the processes should report the number of errors or timing data etc
    """

    started_testing = time.time()
    started_testing_str = get_time_str(started_testing)

    timeout_timestamp = 0
    if timeout > 0:
        timeout_timestamp = started_testing + timeout
    timeout_timestamp_str = get_time_str(timeout_timestamp)

    ongoing_log_name = f"swarm_test_{started_testing_str}" + ".txt"
    swarm_tests_dir = os.path.join(directories_and_overrides["LOG_DIR"], "swarm_tests")
    os.makedirs(swarm_tests_dir, exist_ok=True)
    
    if log_file == None:
        log_file = os.path.join(swarm_tests_dir, ongoing_log_name)
        with open(log_file, "w") as f:
            f.write("")

    write_to_log(log_file, f"Started testing at {started_testing_str}")
    if timeout_timestamp > 0:
        write_to_log(log_file, f"Testing until {timeout_timestamp_str}")

    # this random generator is used to generate random seeds for all processes
    swarm_random = random.Random(swarm_random_seed)
    write_to_log(log_file, f"Random seed: {swarm_random_seed}")

    main_processes = get_main_processes(p)

    # load swarm config template
    if isinstance(swarm_config_template["SUPPORTED_DSL"], str):
        dsls = [swarm_config_template["SUPPORTED_DSL"]]
    else:
        dsls = swarm_config_template["SUPPORTED_DSL"]["values"]
    mode = swarm_config_template["TESTING_MODE"]

    # initialize stats objects for each dsl.
    # used to display an overview
    stats_by_dsl = {}
    for dsl in dsls:
        stats_by_dsl[dsl] = {
            "last100": [],
            # "running_processes": dsl_process_counts[dsl],
        }
        for attr in ["iterations", "comp_errors", "miscomps", "other_errors", "comp_timeout", "exec_timeout", "uncaught_errors", "successes", "last_iteration_time"]:
            stats_by_dsl[dsl][attr] = 0
    
    stats_by_dsl["overall"] = {
        "running_processes": main_processes,
        "stopped_processes": 0
    }

    # generate arguments for each process.
    # this includes the random seed each process will use to generate the config files for its test iterations
    args = []
    for i in range(main_processes):
        # must be a number!
        tag = str(i)

        # random seed for each process
        process_random_seed = swarm_random.randint(0, 4242424242)
        args.append((tag, directories_and_overrides, process_random_seed, swarm_config_template, store_miscomps, collect_stats))

    # if we have multiple processes, start testing in a pool. Testing stops after either the timeout is reached or a keyboard interrupt is detected.
    # This also allows us to monitor the progress.
    if main_processes > 1:
        return start_runs_multiprocessing(main_processes, args, timeout_timestamp, stats_by_dsl, log_file, started_testing, mode, swarm_random_seed, silent)
    # if we have only one processor, let it run until either the timeout is reached or a keyboard interrupt is detected.
    # note that we cannot monitor the progress in this case.
    # this is primarily used for the experiments (see src/experiments)
    else:
        return start_runs_single_processor(args, timeout_timestamp, stats_by_dsl, log_file, started_testing, mode, swarm_random_seed, silent)

def start_runs_single_processor(args, timeout_timestamp, stats_by_dsl, log_file, started_testing, mode, swarm_random_seed, silent):
    # This swarm test run can be invoked as a subroutine (see e.g., see src/experiments)
    # We therefore collect some data to return after the swarm test run has concluded
    results = {
        "timings": {},
        "iterations": {},
        "stats": {}
    }

    stop_event = threading.Event()
    event_queue = queue.Queue()
    # init_signal_handler(stop_event)
    try:
        updated_args = [(*arg, stop_event, event_queue, timeout_timestamp) for arg in args]
        run(*updated_args[0])

    except Exception:
        print(traceback.format_exc())
        write_to_log(log_file, traceback.format_exc())
        stop_event.set()
    finally:
        write_to_log(log_file, "Process has been terminated.")
    
    stats = process_events(stats_by_dsl, event_queue, time.time(), log_file, started_testing, mode, swarm_random_seed, True)
    
    # extract timings from stats
    results["timings"] = {dsl: stats["timings"] for dsl, stats in stats.items() if "timings" in stats}
    results["iterations"] = {dsl: stats["iterations"] for dsl, stats in stats.items() if "iterations" in stats}
    results["stats"] = copy.deepcopy(stats)
    del results["stats"]["overall"]
    for dsl in results["stats"]:
        for key in ["last100", "last_iteration_time", "timings"]:
            if key in results["stats"][dsl]: del results["stats"][dsl][key]

    return results

def start_runs_multiprocessing(main_processes, args, timeout_timestamp, stats_by_dsl, log_file, started_testing, mode, swarm_random_seed, silent):
    with Manager() as manager:
        stop_event = manager.Event()
        event_queue = manager.Queue()
        init_signal_handler(stop_event)
        with Pool(processes=main_processes) as pool:
            try:
                # start all processes with their respective args. This will run in the background.
                updated_args = [(*arg, stop_event, event_queue) for arg in args]
                pool_res = pool.starmap_async(run, updated_args)

                # lists to keep track of events
                events_last_minute = []
                events_last_10_minutes = []

                # print overview every second
                while not stop_event.is_set():
                    current_time = time.time()
                    # check if have reached the timeout
                    if timeout_timestamp > 0 and current_time > timeout_timestamp:
                        write_to_log(log_file, "shutting down swarm test...")
                        stop_event.set()

                    # print overview based on events
                    # stats_by_dsl is not accessed by workers, so it's safe to mutate it here
                    stats_by_dsl = process_events(stats_by_dsl, event_queue, current_time, log_file, started_testing, mode, swarm_random_seed, silent, events_last_minute, events_last_10_minutes)

                    # sleep a second before getting the next batch of events
                    time.sleep(1)

            except Exception:
                print(f"An error occurred in the pool:")
                print(traceback.format_exc())
                write_to_log(log_file, traceback.format_exc())
                stop_event.set()
            finally:
                # consume all events still in the queue
                while not event_queue.empty():
                    event_queue.get()
                try:
                    # wait 10s for the sub processes to finish
                    pool_res.get(10)
                except Exception:
                    pass
                pool.terminate()
                pool.join()
                write_to_log(log_file, "All pool processes have been terminated.")
                write_to_log(log_file, print_stats_table(stats_by_dsl, 0, 0, started_testing, mode, swarm_random_seed, silent=silent))

def run(tag, directories_and_overrides, process_random_seed, swarm_config_template, store_miscomps, collect_stats, stop_event, event_queue, timeout_timestamp=0):
    overrides = copy.deepcopy(directories_and_overrides)
    overrides["TEST_DIR"] = os.path.join(directories_and_overrides["TEST_DIR"], tag)
    overrides["PROCESS_TAG"] = tag
    config_path = os.path.join(directories_and_overrides["CONFIGS_DIR"], f"{tag}_config.json")

    # store_miscomps is the directory where configs triggering miscompilations are stored
    # check if it exists
    if store_miscomps != None and not os.path.exists(store_miscomps):
        error_event = {
            "type": "exception",
            "dsl": config.get("SUPPORTED_DSL"),
            "process": tag,
            "exception": f"{store_miscomps} (`store_miscomps`): path does not exist",
            "timestamp": end,
        }
        event_queue.put(error_event)
        return


    # random generator for this process
    process_random = random.Random(process_random_seed)
    
    # keep track of uncaught errors. When we have 3 in a row, terminate the process.
    uncaught_errors_in_a_row = 0

    while not stop_event.is_set():
        try:
            start = time.time()

            # this is used if we only have a single process
            # if we have multiple instances of `run` in parallel, the stop_event handles this
            if timeout_timestamp != 0 and start > timeout_timestamp:
                stop_event.set()
                break

            config.create_config_json(copy.deepcopy(swarm_config_template), config_path, overrides, process_random)
            config.initialize(config_path)
            # store original config. We will need it in the experiments in case of a miscompilation
            original_config = copy.deepcopy(config.get_all())
            status, timings = main_pipeline(log_tag=tag, silent=True)
            
            end = time.time()
            exec_time = end - start
            
            # reset counter
            uncaught_errors_in_a_row = 0

            event = {
                "dsl": config.get("SUPPORTED_DSL"),
                "iteration_time": exec_time,
                "timestamp": end,
                "timings": timings,
            }
            
            if status == 0:
                event["type"] = "successes"
            elif status == 1:
                event["type"] = "miscomps"
                # if store_miscomps is set, store the config in the specified dir. Used by the experiments
                if store_miscomps != None:
                    # event["config"] = original_config
                    # record timestamp when bug was detected
                    original_config["BUG_FOUND_TIMESTAMP"] = end
                    config_storage_path = os.path.join(store_miscomps, f"miscomp_{str(end).replace('.', '_')}.json")
                    with open(config_storage_path, 'w') as json_file:
                        json.dump(original_config, json_file, indent=4)
            elif status == 2:
                event["type"] = "comp_errors"
            elif status == 3:
                event["type"] = "other_errors"
            elif status == 4:
                event["type"] = "comp_timeout"
            elif status == 5:
                event["type"] = "exec_timeout"

            # if we are interested in the stats, put event in the queue
            if collect_stats and not stop_event.is_set():
                event_queue.put(event)

        except Exception:
            uncaught_errors_in_a_row += 1
            end = time.time()
            event = {
                "type": "exception",
                "dsl": config.get("SUPPORTED_DSL"),
                "process": tag,
                "exception": traceback.format_exc(),
                "timestamp": end,
            }
            if not stop_event.is_set():
                event_queue.put(event)
            if uncaught_errors_in_a_row >= 3:
                # notify main process
                timestamp = time.time()
                if not stop_event.is_set():
                    event_queue.put({"type": "process_stopped", "process": tag, "timestamp": timestamp})
                break

def process_events(stats_by_dsl, event_queue, current_time, log_file, started_testing, mode, swarm_random_seed, silent, events_last_minute=None, events_last_10_minutes=None):
    """
    Processes the events in `event_queue`.
    Extracts stats and prints an overview table.
    Also extracts configs of miscompilations.
    Returns a tuple with the first value being a list of dicts containing the timestamps and configs of miscompilations, and the second value being a summary of the stats.
    """

    stats = copy.deepcopy(stats_by_dsl)

    if events_last_minute == None:
        events_last_minute = []
    if events_last_10_minutes == None:
        events_last_10_minutes = []

    while not event_queue.empty():
        event = event_queue.get()
        dsl = event["dsl"] if "dsl" in event else None

        # process terminated
        if event["type"] == "process_stopped":
            stats["overall"]["running_processes"] -= 1
            stats["overall"]["stopped_processes"] += 1
            if "process" in event and "timestamp" in event:
                ts = get_time_str(event['timestamp'])
                write_to_log(log_file, f"Process {event['process']} stopped at {ts}")
            else:
                write_to_log(log_file, "Received bad event:")
                write_to_log(log_file, event)
            continue

        stat = stats[dsl]
        
        # process raised an unexpected exception
        if event["type"] == "exception":
            stat["iterations"] += 1
            stat["uncaught_errors"] += 1
            ts = get_time_str(event['timestamp'])
            write_to_log(log_file, f"Process {event['process']} ({event['dsl']}) threw an uncaught exception:")
            write_to_log(log_file, event["exception"])

        # normal iteration
        else:
            stat["iterations"] += 1
            stat[event["type"]] += 1
            stat["last_iteration_time"] = event["iteration_time"]
            stat["last100"].append(event["iteration_time"])
            # get rid of the oldest value so we have the newest 100
            if len(stat["last100"]) > 100:
                stat["last100"].pop(0)
            events_last_minute.append(event)
            events_last_10_minutes.append(event)

            # add timings to the stats
            if "timings" not in stat:
                stat["timings"] = {}
            # we are only interested in timings for iterations that did not timeout, crash etc
            if event["type"] in ["successes", "miscomps"]:
                if "timings" not in stat or stat["timings"] == {}:
                    stat["timings"] = event["timings"]
                else:
                    for k,v in event["timings"].items():
                        stat["timings"][k] += v


    # evict old events
    events_last_minute = [event for event in events_last_minute if current_time - event["timestamp"] <= 60]
    events_last_10_minutes = [event for event in events_last_10_minutes if current_time - event["timestamp"] <= 600]

    print_stats_table(stats, len(events_last_minute), len(events_last_10_minutes), started_testing, mode, swarm_random_seed, silent=silent)

    return stats


# RERUN CONFIGS
def run_with_configs(configs_path, directories, p):
    """
    Given a directory containing config files, run the main testing procedure using these configs.
    Double the respective timeouts for compilation/execution.
    uses a 95% of the <p> available cores (or 1).
    """
    config_files = [f for f in os.listdir(configs_path) if f.endswith(".json")]
    main_processes = get_main_processes(p)    
    
    if main_processes > 1:
        return start_reruns_multiprocessing(directories, configs_path, config_files, main_processes)
    else:
        return start_reruns_single_processor(directories, configs_path, config_files)

def start_reruns_multiprocessing(directories, configs_path, config_files, main_processes):
    results = []
    with Manager() as manager:
        event_queue = manager.Queue()

        # prepare args for each main process
        args_list = [
            (str(i), [], copy.deepcopy(directories), event_queue)
            for i in range(main_processes)
        ]
        
        for i, filename in enumerate(config_files):
            args_list[i % main_processes][1].append(os.path.join(configs_path, filename))

        with Pool(processes=main_processes) as pool:
            pool.map(re_run, args_list)

        # process all events
        while not event_queue.empty():
            event = event_queue.get()
            if event["type"] == "success":
                results.append({
                    "config": event["config"]
                })

    return results

def start_reruns_single_processor(directories, configs_path, config_files):
    results = []
    event_queue = queue.Queue()

    # prepare args for each main process
    args = ("0", [os.path.join(configs_path, filename) for filename in config_files], copy.deepcopy(directories), event_queue)
    re_run(args)

    # process all events
    while not event_queue.empty():
        event = event_queue.get()
        if event["type"] == "success":
            results.append({
                "config": event["config"]
            })

    return results

def re_run(args):
    tag, config_paths, overr, event_queue = args

    for config_path in config_paths:
        overrides = copy.deepcopy(overr)
        log_tag = f"rerun_{os.path.basename(config_path).split('.')[0]}"
        # rename test dir so parallel processes do not interfere with each other
        overrides["TEST_DIR"] = os.path.join(overrides["TEST_DIR"], tag)
        overrides["PROCESS_TAG"] = tag
        config.initialize(config_path)

        # store original config
        og_config = copy.deepcopy(config.get_all())

        # overwrite directories (configs might come from a different machine)
        for key, value in overrides.items():
            config.set(key, value)

        # double timeouts
        config.set("TIMEOUT", config.get("TIMEOUT") * 2)
        config.set("EX_TIMEOUT", config.get("EX_TIMEOUT") * 2)

        try:
            status, _timings = main_pipeline(log_tag=log_tag, silent=True)
            if status == 0:
                event = {
                    "type": "success",
                    "config": og_config
                }
                event_queue.put(event)
        except Exception as e:
            print(f"Process {tag}: Uncaught Exception while rerunning config: {config_path}:")
            print(e)

def rerun_ttb(config_files, directories):
    """
    Rerun all files in `config_files` until the first one is successful.
    Return path of first successful one.
    Used for the time to bug experiments.
    """

    for config_path in config_files:
        overrides = copy.deepcopy(directories)
        log_tag = f"rerun_{os.path.basename(config_path).split('.')[0]}"
        overrides["PROCESS_TAG"] = "0"
        config.initialize(config_path)

        # overwrite directories
        for key, value in overrides.items():
            config.set(key, value)

        try:
            status, _timings = main_pipeline(log_tag=log_tag, silent=True)
            # if the run was successful
            if status == 0:
                return config_path
        except Exception as e:
            print(f"{log_tag}: Uncaught Exception while rerunning config: {config_path}:")
            print(e)
    
    return None

