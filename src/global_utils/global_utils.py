import string
import os
import time
import shutil

c_keywords = ["alignas", "alignof", "auto", "bool", "break", "case", "char", "const", "constexpr", "continue", "default", "do", "double", "else", "enum", "extern", "false", "float", "for", "goto", "if", "inline", "int", "long", "nullptr", "register", "restrict", "return", "short", "signed", "sizeof", "static", "static_assert", "struct", "switch", "thread_local", "true", "typedef", "typeof", "typeof_unqual", "union", "unsigned", "void", "volatile", "while", "_Alignas", "_Alignof", "_Atomic", "_BitInt", "_Bool", "_Complex", "_Decimal128", "_Decimal32", "_Decimal64", "_Generic", "_Imaginary", "_Noreturn", "_Static_assert", "_Thread_local", "using", "throw", "errno", "bitor", "bitand", "bitxor", "catch", "compl", "htons", "htonl", "_rdtsc", "_rdpmc", "_rotwl", "ntohs", "ntohl"]
python_keywords = ["False", "None", "True", "and", "as", "assert", "async", "pass", "raise", "range", "return", "try", "while", "with", "yield", "import", "in", "is", "lambda", "nonlocal", "not", "or", "else", "except", "finally", "for", "from", "global", "if", "await", "break", "class", "continue", "def", "del", "elif", "min", "max", "abs", "floor", "ceil"]
forbidden_strings = c_keywords + python_keywords

global_silent = False

def random_string(randomness, length=5, dont_use = None):
    if dont_use == None: dont_use = []
    result = ''.join(randomness.choices(string.ascii_lowercase, k=length))
    if result in (forbidden_strings + dont_use):
        return random_string(randomness, length, dont_use)
    return result

def move_log(src, dst):
    shutil.copy(src, dst)
    os.remove(src)

def log_line(log_file, text):
    with open(log_file, 'a') as f:
        f.write(text + "\n")

def log_heading(log_file, heading_text):
    heading = "\n" + ("=" * len(heading_text)) + "\n" + heading_text + "\n" + ("=" * len(heading_text)) + "\n"
    console_line(heading_text)
    with open(log_file, 'a') as f:
        f.write(heading)

def log_subheading(log_file, heading_text):
    heading = "\n" + heading_text + "\n" + ("-" * len(heading_text)) + "\n"
    with open(log_file, 'a') as f:
        f.write(heading)

def log_summary(log_file, lines):
    log_subheading(log_file, "Summary:")
    for l in lines:
        log_line(log_file, l)
    console_line("\t" + "\n\t\t".join(["Summary:"] + lines))

def console_line(text):
    if not global_silent:
        print(text)

def console_replacement_line(text):
    if not global_silent:
        print(text + " "*20, end="\r")

def create_dir(path):
    """Create a directory if it doesn't exist. Return True if directory was created."""
    if not os.path.exists(path):
        os.makedirs(path)
        return True
    return False

def create_log_dirs(log_dir, temp_log_dir):
    create_dir(log_dir)
    miscomp_dir = os.path.join(log_dir, "miscompilations")
    comp_error_dir = os.path.join(log_dir, "compiler_errors")
    comp_timeouts_dir = os.path.join(log_dir, "compiler_timeouts")
    ex_timeouts_dir = os.path.join(log_dir, "execution_timeouts")
    other_dir = os.path.join(log_dir, "other_errors")
    create_dir(log_dir)
    create_dir(miscomp_dir)
    create_dir(comp_error_dir)
    create_dir(comp_timeouts_dir)
    create_dir(ex_timeouts_dir)
    create_dir(other_dir)

    # for ongoing logs
    create_dir(temp_log_dir)

def get_time_str(seconds_since_epoch):
    return time.strftime('%Y-%m-%d_%H-%M-%S', time.localtime(seconds_since_epoch))

# adapted from https://stackoverflow.com/a/24542445
def seconds_to_timeframe(seconds):
    result = []
    intervals = (
        ('weeks', 604800),
        ('days', 86400),
        ('hours', 3600),
        ('minutes', 60),
        ('seconds', 1),
    )

    for name, count in intervals:
        value = seconds // count
        if value:
            seconds -= value * count
            if value == 1:
                name = name.rstrip('s')
            result.append("{} {}".format(value, name))
    return ', '.join(result)

def print_stats_table(stats_by_dsl, iterations_last_minute, iterations_last_10_minutes, started_testing, mode, swarm_random_seed, silent=False):
    """
    Print the stats grouped by DSL in a table format.
    """
    # clear the console
    if not silent:
        print("\033[H\033[J", end="")

    overall_stats = stats_by_dsl["overall"]
    stats_by_dsl = {dsl: stat for dsl, stat in stats_by_dsl.items() if dsl != "overall"}

    headers = ["iters", "CompE", "MisComp", "Comp_TO", "Exec_TO", "OtherE", "Unc", "Succ", "Latest", "Avg_100"]
    header_line = f"{'DSL':^18}" + "||" + "|".join(f"{header:^7}" for header in headers)
    separator_line = "-" * len(header_line)
    double_line = "=" * len(header_line)

    t = "Swarm Testing: " + str(mode)
    title = [double_line, t, double_line]

    table = [separator_line, header_line, double_line]

    total_iterations = total_comp_errors = total_miscomps = 0
    total_other_errors = total_uncaught_errors = total_successes = 0
    total_comp_timeouts = total_exec_timeouts = 0
    total_last_iteration_time = total_avg_last100 = 0
    count = len(stats_by_dsl) if stats_by_dsl else 1

    for dsl_str, stat in stats_by_dsl.items():
        non_zero_last_100 = [s for s in stat["last100"] if s != 0]
        avg_last100 = sum(non_zero_last_100) / len(non_zero_last_100) if non_zero_last_100 else 0
        row = [
            stat["iterations"],
            stat["comp_errors"],
            stat["miscomps"],
            stat["comp_timeout"],
            stat["exec_timeout"],
            stat["other_errors"],
            stat["uncaught_errors"],
            stat["successes"],
            round(stat["last_iteration_time"], 2),
            round(avg_last100, 2)
        ]
        row_line = f"{dsl_str:^18}" + "||" + "|".join(f"{str(item):^7}" for item in row)
        table.extend([row_line, separator_line])

        total_iterations += stat["iterations"]
        total_comp_errors += stat["comp_errors"]
        total_miscomps += stat["miscomps"]
        total_comp_timeouts += stat["comp_timeout"]
        total_exec_timeouts += stat["exec_timeout"]
        total_other_errors += stat["other_errors"]
        total_uncaught_errors += stat["uncaught_errors"]
        total_successes += stat["successes"]
        total_last_iteration_time += stat["last_iteration_time"]
        total_avg_last100 += avg_last100

    # only print totals if we have more than 1 line in the main table
    if count > 1:
        totals_row = [
            total_iterations,
            total_comp_errors,
            total_miscomps,
            total_comp_timeouts,
            total_exec_timeouts,
            total_other_errors,
            total_uncaught_errors,
            total_successes,
            round(total_last_iteration_time / count, 2) if count > 0 else 0,
            round(total_avg_last100 / count, 2) if count > 0 else 0
        ]
        totals_line = f"{'Totals':^18}" + "||" + "|".join(f"{str(item):^7}" for item in totals_row)
        table.extend(["\n", separator_line, header_line, double_line, totals_line, double_line])


    info = [
        f"Started: {get_time_str(started_testing)}",
        f"iterations/min: {iterations_last_minute}",
        f"iterations/10min: {iterations_last_10_minutes}",
        f"Random Seed: {swarm_random_seed}",
        f"Running Processes: {overall_stats['running_processes'] - overall_stats['stopped_processes']}/{overall_stats['running_processes']}",
    ]
    hints = ["Ctrl+C (once): shutdown", "Ctrl+C (twice): exit immediately"]

    if not silent:
        print("\n".join(title))
        print("\n")
        print("\n".join(info))
        print("\n")
        print("\n".join(table))
        print("\n")
        print("\n".join(hints))

    return "\n".join(table)
