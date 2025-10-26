import os
import importlib.util
import inspect
from pydantic import BaseModel

import os
import importlib.util
import inspect
from typing import List, Literal
import json
from pydantic import BaseModel, Field
from collections import defaultdict
from fuzzywuzzy import fuzz



class TrackingType(BaseModel):
    """Need to come up with a list of """


class BenchMark(BaseModel):
    importance: int = Field(le=11, description="importance field is to tracking data.") 



class BenchMarkTopics(BaseModel):
    """I should do some bench mark still.  I """
    rel_topics: Literal['']



class PyField(BaseModel):
    pyfield: str = Field(..., description="name of model field.")


class PyClass(BaseModel):
    pyclass: str = Field(..., description="name of model class")



class OutputSchema(BaseModel):
    api_model: str = Field(..., description="provided API model.")
    filename: str = Field(..., description="filename of pydantic model.")
    key_classes: List[PyClass] = Field(default_factory=list, description="")
    summary: str = Field(..., description="entire module big picture.")
    #primary:



class GenInput1(BaseModel):
    api_model: str = Field(..., description="provided API model.")
    filename: str = Field(..., description="filename of pydantic model")






def load_module_from_path(module_name, file_path):
    """Dynamically loads a module from a given file path."""
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

def get_pydantic_models(module):
    """Extracts all Pydantic models from a given module."""
    models = {}
    for name, obj in inspect.getmembers(module):
        if inspect.isclass(obj) and issubclass(obj, BaseModel) and obj is not BaseModel:
            models[name] = obj
    return models

def convert_model_to_schema(py_file_path, output_schema_file=None):
    """
    Loads the root Pydantic model from a Python file and generates a JSON schema.
    
    Args:
        py_file_path (str): Path to the Python file.
        output_schema_file (str, optional): If provided, saves the schema to this file.
    
    Returns:
        dict: The JSON schema of the root model.
    """
    module_name = os.path.splitext(os.path.basename(py_file_path))[0]  # Extract module name
    module = load_module_from_path(module_name, py_file_path)

    models = get_pydantic_models(module)

    if not models:
        print(f"No Pydantic models found in {py_file_path}")
        return None

    # Assume the first model in the file is the "root" model
    root_model_name, root_model = next(iter(models.items()))

    # Get schema (Pydantic v2 uses model_json_schema, v1 uses .schema())
    try:
        schema = root_model.model_json_schema()  # Pydantic v2
    except AttributeError:
        schema = root_model.schema()  # Pydantic v1 fallback

    # Save schema to a file if an output path is provided
    if output_schema_file:
        with open(output_schema_file, "w") as f:
            json.dump(schema, f, indent=4)
        print(f"Schema for {root_model_name} saved to {output_schema_file}")

    return schema


def extract_models_from_directory(root_dir):
    """
    Extracts all Pydantic models from Python files in a directory.

    Returns:
        dict: Mapping of {model_name: [(file_path, model_dir)]}
    """
    model_dict = defaultdict(list)

    for root, _, files in os.walk(root_dir):
        for file in files:
            if file.endswith(".py") and not file.startswith("__"):
                file_path = os.path.join(root, file)
                module_name = os.path.splitext(file)[0]  # Strip .py extension
                
                try:
                    module = load_module_from_path(module_name, file_path)
                    models = get_pydantic_models(module)

                    for model_name in models.keys():
                        if (file_path, root) not in model_dict[model_name]:
                            model_dict[model_name].append((file_path, root))
                
                except Exception as e:
                    print(f"Error loading {file_path}: {e}")

    return model_dict


def fuzzy_group_models(model_dict, threshold=90):
    """
    Groups similar Pydantic model names based on fuzzy matching.

    Args:
        model_dict (dict): Dictionary {model_name: [(file_path, model_dir)]}
        threshold (int): Similarity threshold (default = 90)

    Returns:
        defaultdict(list): Canonical model name → List of similar models & their files.
    """
    grouped_models = defaultdict(list)
    seen_models = set()

    for model_name, file_data in model_dict.items():
        # Check if model is already grouped
        if model_name in seen_models:
            continue

        grouped_models[model_name].extend(file_data)
        seen_models.add(model_name)

        # Compare to other models
        for other_model in model_dict.keys():
            if other_model != model_name and fuzz.ratio(model_name, other_model) >= threshold:
                grouped_models[model_name].extend(model_dict[other_model])
                seen_models.add(other_model)

    return grouped_models



def save_grouped_models(grouped_models, output_file="grouped_pydantic_models.json"):
    """
    Saves the grouped model data to a JSON file.
    """
    formatted_data = {key: {"files": val} for key, val in grouped_models.items()}

    with open(output_file, "w") as f:
        json.dump(formatted_data, f, indent=4)

    print(f"Grouped models saved to {output_file}")



def pretty_print_os_walk(root_dir, filepath=None):
    """Recursively prints the directory structure of root_dir in a tree format.
       If filepath is provided, writes to a file; otherwise, prints to stdout.
    """
    output = []

    for root, dirs, files in os.walk(root_dir):
        level = root.replace(root_dir, "").count(os.sep)
        indent = "│   " * (level - 1) + "├── " if level > 0 else ""
        output.append(f"{indent}{os.path.basename(root)}/")

        sub_indent = "│   " * level + "├── "
        for file_name in files:
            output.append(f"{sub_indent}{file_name}")

    # Write to file if filepath is provided, otherwise print
    if filepath:
        with open(filepath, "w") as f:
            f.write("\n".join(output) + "\n")
    else:
        print("\n".join(output))


def load_module_from_path(module_name, file_path):
    """Dynamically loads a module from a given file path."""
    spec = importlib.util.spec_from_file_location(module_name, file_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def get_pydantic_models(module):
    """Extracts all Pydantic models from a given module."""
    models = {}
    for name, obj in inspect.getmembers(module):
        if inspect.isclass(obj) and issubclass(obj, BaseModel) and obj is not BaseModel:
            models[name] = obj
    return models


def get_model_fields(model):
    """Returns a dictionary of field names and their types for a given Pydantic model."""
    return {field: str(model.__annotations__[field]) for field in model.__annotations__}


def pretty_print_pydantic_hierarchy(root_module, root_path, filepath=None):
    """Scans a directory, loads Pydantic models, and prints class and field hierarchy.
       If filepath is provided, writes to a file; otherwise, prints to stdout.
    """
    output = []

    for root, _, files in os.walk(root_path):
        # Derive module path relative to root_module
        module_base = root.replace(root_path, "").strip(os.sep).replace(os.sep, ".")
        if module_base:
            module_base = f"{root_module}.{module_base}"
        else:
            module_base = root_module

        output.append(f"\n{module_base}/")

        for file in files:
            if file.endswith(".py") and not file.startswith("__"):
                file_path = os.path.join(root, file)
                module_name = f"{module_base}.{file[:-3]}"  # Strip .py extension

                try:
                    module = load_module_from_path(module_name, file_path)
                    models = get_pydantic_models(module)

                    if models:
                        output.append(f"  ├── {file}")
                        for model_name, model in models.items():
                            output.append(f"  │   ├── class {model_name}:")
                            fields = get_model_fields(model)
                            for field_name, field_type in fields.items():
                                output.append(f"  │   │   ├── {field_name}: {field_type}")
                    else:
                        output.append(f"  ├── {file} (No Pydantic models found)")
                except Exception as e:
                    output.append(f"  ├── {file} (Error loading module: {e})")

    # Write to file if filepath is provided, otherwise print
    if filepath:
        with open(filepath, "w") as f:
            f.write("\n".join(output) + "\n")
    else:
        print("\n".join(output))



if __name__ == "__main__":
    from pathlib import Path
    # Adjust the directory path
    root_path = "/home/wpierce/seller_request/higher_hangers/pydantic_models"
    root_path = "/home/wpierce/seller_request/userkit"

    pretty_print_os_walk(root_path)
    exit()
    # Step 1: Extract all models from directory
    model_dict = extract_models_from_directory(root_path)

    # Step 2: Group similar models using fuzzy matching
    grouped_models = fuzzy_group_models(model_dict, threshold=90)

    # Step 3: Save output for analysis
    # save_grouped_models(grouped_models)

    # Print summary
    for model, files in grouped_models.items():
        files = list(files)
        if len(files) == 1:
            continue
        print(f"\nModel: {model}")
        for file_path, model_dir in files:
            vv = Path(file_path).relative_to("/home/wpierce/seller_request/higher_hangers/pydantic_models")

            model_dir = Path(model_dir).relative_to("/home/wpierce/seller_request/higher_hangers/pydantic_models")
            print(f"  - Found in: {vv}")


# if __name__ == "__main__":
#     pass
#     # Example Usage
#     root_module = "higher_hangers.pydantic_models"
#     root_path = "/home/wpierce/seller_request/higher_hangers"  # Adjust this to your actual directory
#     output_file = "pydantic_hierarchy.txt"  # Set to None to print to console

#     pretty_print_pydantic_hierarchy(root_module, root_path, filepath=output_file)


# # # Example usage
# # root_directory = "/home/wpierce/seller_request/higher_hangers"  # Change this to your desired path
# # pretty_print_pydantic_hierarchy(root_directory)

# # Example Usage
# root_module = "higher_hangers.pydantic_models"
# root_path = "/home/wpierce/seller_request/higher_hangers"  # Adjust this to your actual directory
# pretty_print_pydantic_hierarchy(root_module, root_path)