import asyncio

# I want function that uses BeautifulSoup to find name and href of all urls to .csv files on the osha_url page.
import requests
from bs4 import BeautifulSoup
# base_url = "https://enfxfr.dol.gov/data_catalog/OSHA/osha_"   
# filetypes      = ["accident","accident_abstract","accident_injury","inspection","violation","violation_event","violation_gen_duty_std"]


urls = [
    {
        "name": "osha_accident_20250124.csv.zip",
        "href": "https://enfxfr.dol.gov/../data_catalog/OSHA/osha_accident_20250124.csv.zip"
    },
    {
        "name": "osha_accident_abstract_20250124.csv.zip",
        "href": "https://enfxfr.dol.gov/../data_catalog/OSHA/osha_accident_abstract_20250124.csv.zip"
    },
    {
        "name": "osha_accident_injury_20250124.csv.zip",
        "href": "https://enfxfr.dol.gov/../data_catalog/OSHA/osha_accident_injury_20250124.csv.zip"
    },
    {
        "name": "osha_accident_lookup2_20250124.csv.zip",
        "href": "https://enfxfr.dol.gov/../data_catalog/OSHA/osha_accident_lookup2_20250124.csv.zip"
    },
    {
        "name": "osha_data_dictionary_20250124.csv.zip",
        "href": "https://enfxfr.dol.gov/../data_catalog/OSHA/osha_data_dictionary_20250124.csv.zip"
    },
    {
        "name": "osha_inspection_20250124.csv.zip",
        "href": "https://enfxfr.dol.gov/../data_catalog/OSHA/osha_inspection_20250124.csv.zip"
    },
    {
        "name": "osha_metadata_20250124.csv.zip",
        "href": "https://enfxfr.dol.gov/../data_catalog/OSHA/osha_metadata_20250124.csv.zip"
    },
    {
        "name": "osha_optional_info_20250124.csv.zip",
        "href": "https://enfxfr.dol.gov/../data_catalog/OSHA/osha_optional_info_20250124.csv.zip"
    },
    {
        "name": "osha_related_activity_20250124.csv.zip",
        "href": "https://enfxfr.dol.gov/../data_catalog/OSHA/osha_related_activity_20250124.csv.zip"
    },
    {
        "name": "osha_strategic_codes_20250124.csv.zip",
        "href": "https://enfxfr.dol.gov/../data_catalog/OSHA/osha_strategic_codes_20250124.csv.zip"
    },
    {
        "name": "osha_violation_20250124.csv.zip",
        "href": "https://enfxfr.dol.gov/../data_catalog/OSHA/osha_violation_20250124.csv.zip"
    },
    {
        "name": "osha_violation_event_20250124.csv.zip",
        "href": "https://enfxfr.dol.gov/../data_catalog/OSHA/osha_violation_event_20250124.csv.zip"
    },
    {
        "name": "osha_violation_gen_duty_std_20250124.csv.zip",
        "href": "https://enfxfr.dol.gov/../data_catalog/OSHA/osha_violation_gen_duty_std_20250124.csv.zip"
    }
]

if __name__ == "__main__":
    osha_url = "https://enforcedata.dol.gov/views/data_summary.php"
    links = get_csv_links(osha_url)
    for text, href in links:
        print(text, href)