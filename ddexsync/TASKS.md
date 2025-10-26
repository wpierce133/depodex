

# Unify regular expressions to one simple line.

```re
(lined_text((line_prefix((time)*(page or line)))(EXAMINATION)?(ALLCAPS\:)?(QA)?(TEXT))$)|(un_lined((page)$|(TEXT)))
```

Use the font dict to align each of the regex match groups.

Find all lines based on mid-align of


```python

from collections import defaultdict

def group_by_header(elements, is_header):
    """
    Groups elements by their nearest preceding header.

    Args:
        elements (list): List of items to process.
        is_header (callable): A function that returns True if an element is a header.

    Returns:
        dict: A dictionary where keys are headers and values are lists of items under them.
    """
    grouped = defaultdict(list)
    current_header = None

    for item in elements:
        if is_header(item):  # Detect a new header
            current_header = item
        elif current_header is not None:
            grouped[current_header].append(item)

    return dict(grouped)

```



I can groupby line early/ go ahead and merge text, and split by regular expression match to get columns, then strip