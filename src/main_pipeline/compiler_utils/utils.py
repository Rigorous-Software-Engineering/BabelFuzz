import itertools
import psutil


def kill_process_recursive(pid: int):
    counter = 0
    try:
        p = psutil.Process(pid)
    except psutil.NoSuchProcess as e:
        return counter
    for child in p.children(recursive=True):
        try:
            child.kill()
            counter += 1
        except Exception:
            pass
    try:
        p.kill()
        counter = counter + 1
    except Exception:
        pass
    return counter

def get_compiler_options(options):
    """
    Generates all lists for which the following holds:
    - contains exactly one element of every sublist of "required"
    - contains exactly one element of none, one, or more sublists of "optional"
    - does not contain all elements of any sublist of "forbidden"
    """
    # these are all lists of lists
    required = options["required"]
    optional = options["optional"]
    forbidden = options["forbidden"]

    valid_combinations = []

    # one element from each sublist in required
    for required_choice in itertools.product(*required):
        optional_choices = []
        # add None to signal that we don't pick any element from this sublist
        for sublist in optional:
            optional_choices.append([None] + sublist)
        # choose one element from each optional list. If we choose None, we ignore this sublist
        for optional_pick in itertools.product(*optional_choices):
            chosen_optional = [x for x in optional_pick if x is not None]
            combo = list(required_choice) + chosen_optional
            # check that the current combination does not violate one of the forbidden combinations
            if not any(all(f_item in combo for f_item in f) for f in forbidden):
                valid_combinations.append(combo)

    return valid_combinations