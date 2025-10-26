from collections import defaultdict
from typing import List, Dict, Callable, Any


def group_by_header(
    elements: List[Any], is_header: Callable[[Any], bool]
) -> Dict[Any, List[Any]]:
    """
    Groups elements by their nearest preceding header.

    Args:
        elements (List[Any]): List of items to process.
        is_header (Callable[[Any], bool]): A function that returns True 
            if an element is a header.

    Returns:
        Dict[Any, List[Any]]: A dictionary where keys are headers and 
            values are lists of items under them.
    """
    grouped: Dict[Any, List[Any]] = defaultdict(list)
    current_header: Any = None

    for item in elements:
        if is_header(item):  # Detect a new header
            current_header = item
        elif current_header is not None:
            grouped[current_header].append(item)

    return dict(grouped)


# Example Usage
data = [
    "HEADER1", "a", "b", "c",
    "HEADER2", "d", "e", "f",
    "HEADER3", "g", "h"
]

# Example condition: If item starts with "HEADER", it's a header
is_header_fn = lambda x: isinstance(x, str) and x.startswith("HEADER")

grouped_data = group_by_header(data, is_header_fn)

# Output result
for header, items in grouped_data.items():
    print(header, "->", items)
