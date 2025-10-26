
#import nltk


# nltk.download('punkt_tab')
# nltk.download('punkt')
# nltk.download('words')
# nltk.download('averaged_perceptron_tagger')
# nltk.download('maxent_ne_chunker')
# nltk.download('stopwords')

from nltk.corpus import words
from nltk.tokenize import word_tokenize
import string
import re



def remove_line_numbers(text):
    return re.sub(r'^·\d+··', '', text, flags=re.MULTILINE)


def clean_special_characters(text):
    return re.sub(r'[·]+', ' ', text)


# Load English words
english_words = set(words.words())


def calculate_word_validity(text):
    text = remove_line_numbers(text)
    text = clean_special_characters(text)
    # Tokenize the text into words
    tokens = word_tokenize(text)

    # Normalize tokens by converting to lowercase and stripping punctuation
    table = str.maketrans('', '', string.punctuation)
    norm_tokens = [wd.lower().translate(table) for wd in tokens]

    # Filter out empty strings
    norm_tokens = [wd for wd in norm_tokens if wd]

    if not norm_tokens:
        return 0.0  # Avoid division by zero

    # Count recognized English words
    recognized = sum(1 for wd in norm_tokens if wd in english_words)

    # Calculate validity ratio
    validity_ratio = recognized / len(norm_tokens)

    return validity_ratio

if __name__=="__main__":
    # Example Usage
    ocr_text = "p e r sx o n   a   l i t t l e   b i t ."
    validity = calculate_word_validity(ocr_text)
    print(f"Word Validity Ratio: {validity:.2f}")  # Output: Word Validity Ratio: 0.20