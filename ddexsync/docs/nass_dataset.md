
# CDR Workflow

CDR data has already been documented by NASS and CISS.

However, I want to create an EDR report schema for each variation of report.

We first need to identify files with similar text in the data limitations. The data limitations are key to understanding the data.

How about simply extract the page text in the data limitations part without the table reader.

After text is extracted for all, groupby the similarity in text.

then sort by page counts (differnt pages means different format), perform comprehensive lattice analysis on just those files

- run chat gpt to create a json schema for each page that can be used to generate pydantic models for that CDR variation.



I think most of the data in the reports are cataloged already.


# Nass Dataset Notes

Years: 2000 - 2015


## NASS/CISS CDR Report PDF Downloads

The National Highway Transportation Safety Administration has been collecting crash data retrieval (CDR) data as part of sampling surveys of crashes accross the United States since 2000.  From 1979 to 2015, the CDR data was collected as part of NHTSA's National Automotive Sampling Survey (NASS), which was subsequently replace with Crash Investigation Sampling System (CISS) from 2016 to present day.  Both NASS and CISS datasets contained fields to capture a variety of data fields from the CDR reports. However, the datasets fail to capture critical elements needed for comprehensive evaluation of the CDR data at scale.

For example, many crashes contain overlapping event data and have specific data limitations and sign conventions that the datasets fail to account for, making it difficult to scientifically evaluate the data.  Further, accident reconstructionists typically have to take data analyst classes to understand these deviations, but these classes cover limited examples of data formats used by various manufacturers through the years, and it is often difficult to gauge exactly what kind of data to expect from a crash data retrieval process until after data is collected.  Accident investigators must then decipher the data to extract pertinent information.

However, many of the challenges and nuiances with understanding data can be overcome by grouping data by schema type, and establishing a methodical approach for analyzing the data associated with each schema.  Establishing CDR schemas eliminate the need for hours of expert training on data interpretation, and allows for standardized automated data interpretation, and subsequently, allows for more robust data analysis at scale.

This study involves methodically parsing the PDF data to create structured schemas.

1. Download all PDF's from 2000-2024 in the NASS and CISS databases.
2. Create a generic parser that can differentiate tables, datatypes, data limitations, etc.
3. Group by data limitation data first.
4. Group clusters of data limitations that follow general data output schema.
5. Decode the VIN's associated with all the reports to cluster make, models, and years of vehicles associated with each data schema.
6. Identify groups of common synonomous data outputs available across all makes, models, and years.
7. Identify all groups with comprehenive data.  Extract images and crush profiles associated with each.
8. Establish crush profiles with post-impact data can be used to estalish A/B crush stiffness coefficients for various impact regions of the vehicle.
9. Train images to estimate crush profiles based on images that can be used to assess delta-v computations.

`vindecoder.py` - download_nass, download_ciss functions download all years of zipped CDR pdf reports, extracts the zip files, and consolidates all the pdfs into a single directory.


Power of Parsing a PDF

Parsing PDF's is a complex task, and involves methodically establishing general patterns in geometric locations of data and data types, and subsequent grouping of the data to establish tables and overall schema.  




The theory

The CDR report data can be organized 



Certain crash data within the reports have been manually extracted and coded into 

 CDR Report raw .pdfs 


National Automotive Sampling Survey (NASS) - 2000-2015
CISS - 2016 - Present


`vin_decode.py`


`nass_xml_process.py`v


# Overview

NASS dataset has corresponding CDR files.



Schema updated yearly


.xsd format
updated yearly
many .xsd 



# """
# When loading the file,

#     except xsdata.exceptions.ParserError as e:
    
# there will ususlly be something like:

# {'complexType': 'VehicleType', 'element': 'Int1strow-driverfrontalairbags'}


# I Need a function that will add
#     <xsd:element name="Int1strow-driverfrontalairbags" type="ImageType"/>  -> </xsd:complexType>
#     <xsd:element ref="Int1strow-driverfrontalairbags" minOccurs="0"/>  -> VehicleType


#  occassionally you get thej lais of al {'element'}

# <xsd:complexType name="VehicleType">
#       <xsd:sequence>
#          <xsd:element ref="Front" minOccurs="0"/>
#          <xsd:element ref="Frontleftoblique" minOccurs="0"/>
#          <xsd:element ref="Left" minOccurs="0"/>
#          <xsd:element ref="Backleftoblique" minOccurs="0"/>
#          <xsd:element ref="Back" minOccurs="0"/>
#          <xsd:element ref="Backrightoblique" minOccurs="0"/>
#          <xsd:element ref="Right" minOccurs="0"/>
#          <xsd:element ref="Frontrightoblique" minOccurs="0"/>
#          <xsd:element ref="Top" minOccurs="0"/>
#          <xsd:element ref="Undercarriage" minOccurs="0"/>
#          <xsd:element ref="Fuelsystem" minOccurs="0"/>
#          <xsd:element ref="Interior1strow" minOccurs="0"/>
#          <xsd:element ref="Int1strow-driverairbag" minOccurs="0"/>
#          <xsd:element ref="Int1strow-driverfrontalairbags" minOccurs="0"/>   # <------- YOU WOULD ADD THIS
#          <xsd:element ref="Int1strow-passengerairbag" minOccurs="0"/>
#          <xsd:element ref="Int1strow-otherairbag" minOccurs="0"/>
#          <xsd:element ref="Int1strow-childrestraint" minOccurs="0"/>
#          <xsd:element ref="Interior2ndrow" minOccurs="0"/>
#          <xsd:element ref="Int2ndrow-airbag" minOccurs="0"/>
#          <xsd:element ref="Int2ndrow-childrestraint" minOccurs="0"/>
#          <xsd:element ref="Interiorotherrow" minOccurs="0"/>
#          <xsd:element ref="Interior-childrestraint" minOccurs="0"/>
#          <xsd:element ref="Vehicleidentifiers" minOccurs="0"/>
#          <xsd:element ref="Miscellaneous" minOccurs="0"/>
#       </xsd:sequence>
#       <xsd:attribute name="VehicleNumber" type="xsd:string" use="optional"/>



# </xsd:complexType>
#    <xsd:element name="Int1strow-childrestraint" type="ImageType"/>
#    <xsd:element name="Int1strow-driverairbag" type="ImageType"/>
#    <xsd:element name="Int1strow-driverfrontalairbags" type="ImageType"/>  #<----- 
#    <xsd:element name="Int1strow-otherairbag" type="ImageType"/>
#    <xsd:element name="Int1strow-passengerairbag" type="ImageType"/>
#    <xsd:element name="Int2ndrow-airbag" type="ImageType"/>
#    <xsd:element name="Int2ndrow-childrestraint" type="ImageType"/>
#    <xsd:element name="Interior-childrestraint" type="ImageType"/>
#    <xsd:element name="Interior1strow" type="ImageType"/>
#    <xsd:element name="Interior2ndrow" type="ImageType"/>
#    <xsd:element name="Interiorotherrow" type="ImageType"/>
#    <xsd:element name="Intrusion" type="SketchType"/>
#    <xsd:element name="Intrusion2" type="SketchType"/>
#    <xsd:element name="Isides" type="SketchType"/>
#    <xsd:element name="Itop" type="SketchType"/>
#    <xsd:element name="Jends" type="SketchType"/>
#    <xsd:element name="Jsides" type="SketchType"/>
#    <xsd:element name="Jtop" type="SketchType"/>
#    <xsd:element name="Kends" type="SketchType"/>
#    <xsd:element name="Ksides" type="SketchType"/>
#    <xsd:element name="Ktop" type="SketchType"/>
#    <xsd:element name="Left" type="ImageType"/>
#    <xsd:element name="Lends" type="SketchType"/>
#    <xsd:element name="Lsides" type="SketchType"/>
#    <xsd:element name="Ltop" type="SketchType"/>
#    <xsd:element name="Mends" type="SketchType"/>
#    <xsd:element name="Miscellaneous" type="ImageType"/>
#    <xsd:element name="Msides" type="SketchType"/>
#    <xsd:element name="Mtop" type="SketchType"/>
#    <xsd:element name="Nends" type="SketchType"/>
#    <xsd:element name="Nsides" type="SketchType"/>
#    <xsd:element name="Ntop" type="SketchType"/>
#    <xsd:element name="Oends" type="SketchType"/>
#    <xsd:complexType name="OnsceneType">
#       <xsd:sequence>

# next save the data and run the refresh

# # """    <xsd:element name="Int1strow-driverfrontalairbags" type="ImageType"/>  -> </xsd:complexType>
# #     <xsd:element ref="Int1strow-driverfrontalairbags" minOccurs="0"/>  -> VehicleType

