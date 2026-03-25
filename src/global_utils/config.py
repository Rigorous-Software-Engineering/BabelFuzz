import json
import ast

_config = None

def initialize(config_path):
    """
    Load the config json file. Has to be called once at the start.
    Subsequent calls overwrite the config.
    """
    global _config
    with open(config_path, 'r') as f:
        _config = json.load(f)

def get(key, default=None):
    """get the config value for the specified key or <default> if the key is not found."""
    if _config is None:
        raise Exception("Configuration not initialized. Please call initialize(config_path) first.")
    return _config.get(key, default)

def get_nested(keys, default=None):
    """get config value for nested keys."""
    if _config is None:
        raise Exception("Configuration not initialized. Please call initialize(config_path) first.")
    
    d = _config
    for key in keys[:-1]:
        if key not in d:
            d[key] = {}
        d = d[key]
    
    return d[keys[-1]]

def get_all():
    return _config

def set(key, value):
    """Overwrite config value."""
    if _config is None:
        raise Exception("Configuration not initialized. Please call initialize(config_path) first.")
    _config[key] = value

def set_nested(keys, value):
    """Overwrite config value for nested keys."""
    if _config is None:
        raise Exception("Configuration not initialized. Please call initialize(config_path) first.")
    
    d = _config
    for key in keys[:-1]:
        if key not in d:
            d[key] = {}
        d = d[key]
    
    d[keys[-1]] = value

def create_config_json(swarm_config_template, json_config_path, overrides, process_random):
    """
    Create a new config file for a test iteration at `json_config_path`.
    Uses `swarm_config_template` to generate configs. For certain items, it uses the `process_random` object to choose configurations.
    `overrides` are applied to replace items of `swarm_config_path`.
    """
    
    config_data = {}
    
    for key, value in swarm_config_template.items():
        config_data[key] = process_value(value, process_random)

    # use overrides (set in swarm_test.py)
    for k,v in overrides.items():
        config_data[k] = v

    # discard information for other DSLs
    dsl = config_data["SUPPORTED_DSL"]
    config_data["FILE_EXTENSION_FOR_DSL"] = config_data["FILE_EXTENSION_FOR_DSL"][dsl]
    config_data["EX_TIMEOUT"] = config_data["EX_TIMEOUT"][dsl]
    config_data["COMPILER_OPTIONS"] = config_data["COMPILER_OPTIONS"][dsl]
    config_data["EXECUTION_OPTIONS"] = config_data["EXECUTION_OPTIONS"][dsl]
    config_data["RUN_RETRIES"] = config_data["RUN_RETRIES"][dsl]

    # filter allowed ops based on DSL
    config_data["FORBIDDEN_OPS"] = config_data["FORBIDDEN_OPS"].get(dsl) or []
    config_data["OPS"]["BIN_OPS"] = {op: weight for op, weight in config_data["OPS"]["BIN_OPS"].items() if op not in config_data["FORBIDDEN_OPS"]}
    del config_data["FORBIDDEN_OPS"]
    config_data["FORBIDDEN_BIN_BOOL_OPS"] = config_data["FORBIDDEN_BIN_BOOL_OPS"].get(dsl) or []
    config_data["OPS"]["BIN_BOOL_OPS"] = [op for op in config_data["OPS"]["BIN_BOOL_OPS"] if op not in config_data["FORBIDDEN_BIN_BOOL_OPS"]]
    del config_data["FORBIDDEN_BIN_BOOL_OPS"]
    config_data["FORBIDDEN_COMP_OPS"] = config_data["FORBIDDEN_COMP_OPS"].get(dsl) or []
    config_data["OPS"]["COMP_OPS"] = [op for op in config_data["OPS"]["COMP_OPS"] if op not in config_data["FORBIDDEN_COMP_OPS"]]
    del config_data["FORBIDDEN_COMP_OPS"]

    # ezpc currently has issues with negative values
    # if "ezpc" in dsl:
    #     config_data["ALLOW_NEGATIVE_VALUES"] = False

    # modify config depending on if negative values are allowed
    if config_data["ALLOW_NEGATIVE_VALUES"] == True:
        # remove BIN_OPS that do not work well with negative values.
        ops_remove = config_data["FORBIDDEN_OPS_WITH_NEGATIVE_NUMBERS"].get(dsl) or []
        config_data["OPS"]["BIN_OPS"] = {op: weight for op, weight in config_data["OPS"]["BIN_OPS"].items() if op not in ops_remove}
    del config_data["FORBIDDEN_OPS_WITH_NEGATIVE_NUMBERS"]

    if config_data["ALLOW_NEGATIVE_VALUES"] == False:
        # set min values to 0, remove negative vars from HELPER_INPUTS
        config_data["MIN_INT_VAL"] = max(config_data["MIN_INT_VAL"], 0)
        config_data["MIN_INIT_INT_VAL"] = max(config_data["MIN_INIT_INT_VAL"], 0)
        config_data["MAX_INT_VAL"] = max(config_data["MAX_INT_VAL"], 0)
        config_data["MAX_INIT_INT_VAL"] = max(config_data["MAX_INIT_INT_VAL"], 0)
        config_data["HELPER_INPUTS"] = {k:v for k,v in config_data["HELPER_INPUTS"].items() if v >= 0}

    # EMP and EzPC do not support ORAM
    if "emp" in dsl or "ezpc" in dsl:
        config_data["USE_ORAM"] = False
    
    # there can't be secret guards (nor revealed secrets) in ezpc
    if "ezpc" in dsl:
        config_data["ALLOW_SECRET_GUARDS"] = False

    with open(json_config_path, 'w') as json_file:
        json.dump(config_data, json_file, indent=4)


def process_value(value, process_random):
    if isinstance(value, list):
        return [process_value(e, process_random) for e in value]
    
    if not isinstance(value, dict):
        return value
    
    if "type" not in value or value["type"] not in ["range", "choose"]:
        result = {}
        for k,v in value.items():
            result[k] = process_value(v, process_random)
        return result
    
    if value["type"] == "range":
        f = value["from"]
        t = value["to"]
        if get_num_type(f) == "int" and get_num_type(t) == "int":
            val1 = int(f)
            val2 = int(t)
            return process_random.randint(min(val1, val2), max(val1, val2))
        elif get_num_type(f) == "float" and get_num_type(t) == "float":
            val1 = float(f)
            val2 = float(t)
            return process_random.uniform(min(val1, val2), max(val1, val2))
        else:
            return None

    elif value["type"] == "choose":
        return process_random.choice(value["values"])
    else:
        return None

def get_num_type(s):
    try:
        int(str(s))
        return "int"
    except ValueError:
        try:
            float(str(s))
            return "float"
        except ValueError:
            return "None"
