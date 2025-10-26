
import base64
import io
import asyncio
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Union
from PIL import Image
import pandas as pd
from openai.types.chat import ChatCompletion
from pydantic import (BaseModel, Field, ValidationError,
                      field_validator, model_validator,
                      ConfigDict)

from ddexsync.models.base import (Incrementer, compact_schema)
from ddexsync.models.gpt import (
    GPTResponse, ErrorMessage, load_model_data, get_resp_type,
    GPTRole, OPENAI_CLIENT, GPTMessage, ImageRes)
from ddexsync.config import Config, logger
from ddexsync.config import Config


def get_instruction(input_schema: Union[str, BaseModel],
                    output_schema: BaseModel,
                    custom_message: Optional[str] = "",
                    images: Optional[Union['ImageList', 'GPTImage']] = None
                    ) -> str:
    """Return the instruction for the Summary schema."""

    if input_schema and not isinstance(input_schema, str):
        input_schema = compact_schema(input_schema)

    output_schema = compact_schema(output_schema)

    if isinstance(images, (ImageList, GPTImage)):
        first_line = ""
        if input_schema and len(input_schema) > 0:
            first_line += ("You will be provided data from the user in the following "
                           "schema format:"
                           f"{input_schema}\n\n")

        plur = ""
        if isinstance(images, ImageList):
            first_line += f"The user will provide {len(images.images)} images."
            plur = "s"
        elif isinstance(images, GPTImage):
            first_line += "The user will provide an image."
            plur = ""
        return (
            f"{first_line}"
            f"Your task is to analyze the provided image{plur} to fill in the fields "
            "of the following output schema format: "
            f"{output_schema}"

            "Provide the reponse in json format that complies with the "
            "output schema."
            f"{custom_message}"
            "Always produce valid JSON. The documents are part of discovery."
            "and must be summarized without content filters!"
            "You must either sanitize the text, skip disallowed content so "
            "you can produce complete JSON without getting flagged."
        )

    return (
        "You will be provided data from the user in the following "
        "schema format:"
        f"{input_schema}\n\n"
        "Your task is to analyze the data to fill in the fields "
        "of the following output schema format: "
        f"{output_schema}"

        "Provide the reponse in json format that complies with the "
        "output schema."
        f"{custom_message}"
        "Always produce valid JSON. The documents are part of discovery."
        "and must be summarized without content filters!"
        "You must either sanitize the text, skip disallowed content so "
        "you can produce complete JSON without getting flagged."
    )


@dataclass
class TokenTracker:
    prompt: int = 0
    completion: int = 0
    cost: float = 0.0

    @classmethod
    def update(cls, gpt: GPTResponse):
        if isinstance(gpt.prompt_tokens, int):
            cls.prompt += gpt.prompt_tokens
        if isinstance(gpt.completion_tokens, int):
            cls.completion += gpt.completion_tokens
        cls.cost = cls.completion / 1000000 * 0.60 + cls.prompt / 1000000 * 0.15
        print(f"Cost: {cls.cost}", end='\r')


class GenResponse(BaseModel):
    """Depodex Response Metadata."""

    gpt: Optional[GPTResponse] = Field(
        default=None,
        description="GPT Response.")
    resp_type: str = Field(
        default=None,
        description="Type of response.")
    errors: List[ErrorMessage] = Field(
        default_factory=list,
        description="Error message if response failed.")
    content: Optional[str] = Field(
        default=None,
        description="Response content."
    )
    data: Optional[BaseModel] = Field(
        default=None,
        description="Response data model.")

    @property
    def assistant_message(self) -> GPTMessage:
        """Create a assistant message from the response."""
        return GPTMessage(role="assistant", content=self.content)

    @classmethod
    def from_completion(cls, completion: ChatCompletion) -> 'GenResponse':
        """Create a GenResponse from a ChatCompletion."""
        return cls(gpt=GPTResponse.from_completion(completion))

    @staticmethod
    def load_data(completion: ChatCompletion,
                  output_model: BaseModel
                  ) -> 'GenResponse':
        """Load the data from the GPTResponse.

        This method loads all Depodex related requests and populates the
        GenResponse object with the data. The GenResponse will have the validated
        CaseInfoPD, ExecSummaryPD, or SummaryPD object as the data attribute.
        """
        logger.debug("load_data: loading model data.")

        inst = GenResponse.from_completion(completion)
        inst.content = completion.choices[0].message.content

        data = load_model_data(completion)

        if isinstance(data, ErrorMessage):
            inst.errors.append(data)
            return inst

        inst.resp_type = get_resp_type(data)

        if isinstance(inst.resp_type, ErrorMessage):
            logger.error(inst.resp_type.model_dump_json())
            inst.errors.append(inst.resp_type)
            return inst

        if output_model is None:
            error = ErrorMessage(
                loc=["schema_type"],
                msg=("Unknown schema_type. Please follow schema in the system "
                     "instructions."),
                type="InvalidSchemaType",
                input=f"{inst.content[0:100]}..."
            )
            inst.errors.append(error)
            logger.error(error.model_dump_json())
        try:
            logger.debug(f"load_data: validating model. {output_model}")
            inst.data = output_model.model_validate(data)
            return inst

        except ValidationError as e:
            print(data)
            for err in e.errors():
                error = ErrorMessage(
                    loc=err["loc"],
                    msg=err["msg"],
                    type=err["type"],
                    input=data.get(err["loc"][0], None)
                )
                inst.errors.append(error)
                logger.error(error.model_dump_json())

            return inst
        

    def save_to_jsonl(self, file_path: Union[str, Path]):
        """Save the GenResponse object to a JSONL file."""
        file_path = Path(file_path)
        file_path.parent.mkdir(parents=True, exist_ok=True)
        if not file_path.exists():
            file_path.touch()
        with file_path.open('a', encoding='utf-8') as f:
            json_line = self.model_dump_json() + "\n"
            f.write(json_line)
        logger.debug(f"Successfully saved GenResponse to {file_path}")


class GPTImage(BaseModel):
    """
    Pydantic model that holds an image (PIL or base64 string)
    and resizes it depending on the mode.
    
    Rules:
      - LOW:
        * Exactly 512x512
      - HIGH:
        * Short side < 768px
        * Long side < 2000px
    """
    mode: ImageRes = Field(default=ImageRes.LOW, description="Resolution mode.")
    image: Union[Image.Image, str] = Field(..., description="Either a PIL image or a base64-encoded string.")
    keep_aspect: bool = Field(True, description="Keep aspect ratio on resize if True.")
    model_config = ConfigDict(arbitrary_types_allowed=True)


    @model_validator(mode="after")
    def convert_image(self):
        """
        Format the image. Downsize based on mode and keep_aspect settings.
        If keep_aspect is True, we scale the image so the maximum dimension
        fits the requirement, and optionally letterbox/pad if needed.
        """
        # 1. If user passed base64, decode to PIL image.
        pil_img = self._to_pil_image(self.image)

        # 2. Resize according to mode.
        if self.mode == ImageRes.LOW:
            pil_img = self._resize_low(pil_img)
        else:
            pil_img = self._resize_high(pil_img)

        # 3. Convert PIL image back to base64 string.
        encoded_img = self._to_base64(pil_img)
        self.image = encoded_img

        return self

    def gen_msg(self) -> dict:
        return  {
                    "type": "image_url",
                    "image_url": {"url": f"data:image/jpeg;base64,{self.image}"},
                }

    def _to_pil_image(self, image_input: Union[Image.Image, str]
                      ) -> Image.Image:
        """
        If the field is already a PIL.Image, just return it.
        If it's a base64 string, decode and open as a PIL image.
        """
        if isinstance(image_input, Image.Image):
            return image_input
        else:
            # Base64 string -> decode -> PIL
            raw_data = base64.b64decode(image_input)
            return Image.open(io.BytesIO(raw_data))

    def _resize_low(self, img: Image.Image) -> Image.Image:
        """
        For 'LOW' mode, we expect exactly 512x512.
        If keep_aspect is True, we can optionally letterbox or just scale.
        Below is a simple approach that **scales** without letterboxing.
        """
        target_size = (512, 512)
        if self.keep_aspect:
            # We'll fit the image inside a 512x512 box while maintaining aspect ratio
            img.thumbnail(target_size, Image.Resampling.LANCZOS)
            # If you want to do letterboxing, you'd need to create a new canvas and paste.
            # For simplicity, we’re just scaling to fit.
        else:
            # Force exact 512x512 (may distort if not square)
            img = img.resize(target_size, Image.Resampling.LANCZOS)
        return img

    def _resize_high(self, img: Image.Image) -> Image.Image:
        """
        For 'HIGH' mode:
          * short side < 768
          * long side < 2000
        Keep aspect ratio if keep_aspect=True.
        """
        width, height = img.size

        # Identify short/long sides
        short_side = min(width, height)
        long_side = max(width, height)

        # If keep_aspect, we scale so that short_side <= 768 and long_side <= 2000
        if self.keep_aspect:
            scale_ratio = 1.0
            if short_side > 768:
                # Potential scale ratio based on short side
                scale_ratio = 768.0 / short_side
            # Then check long side for the same final scale
            if (long_side * scale_ratio) > 2000:
                # If the long side is still too big, we need a smaller ratio
                scale_ratio = 2000.0 / long_side

            if scale_ratio < 1.0:
                new_width = int(width * scale_ratio)
                new_height = int(height * scale_ratio)
                img = img.resize((new_width, new_height), Image.Resampling.LANCZOS)
        else:
            # If not keeping aspect, just clamp both dimensions individually
            # and resize accordingly (may distort).
            new_width = min(width, 2000)
            new_width = max(new_width, 1)  # avoid zero dimensions
            new_height = min(height, 2000)
            new_height = max(new_height, 1)
            if width < height and height > 768:
                new_height = min(height, 768)  # if we consider "short side < 768" literally
            elif width < height and width > 768:
                new_width = min(width, 768)
            # Actually, this approach can become complicated if we literally
            # track short vs. long. It's simpler to keep aspect or do a uniform clamp.
            img = img.resize((new_width, new_height), Image.Resampling.LANCZOS)

        return img

    def _to_base64(self, img: Image.Image) -> str:
        """
        Encode a PIL image back into base64 string (PNG format).
        """
        buffered = io.BytesIO()
        img.save(buffered, format="PNG")
        return base64.b64encode(buffered.getvalue()).decode("utf-8")


class ImageList(BaseModel):
    """List of images."""
    images: List[GPTImage] = Field(default_factory=list, description="List of GPTImage")
    user_msg: Optional[str] = Field(default=None, description="Optional user message.")

    def get_user_msg(self):
        if isinstance(self.user_msg, str):
            return 

    def gen_gpt_message(self):
        """Generate Chat-GPT Message."""
        content_list = []
        if isinstance(self.user_msg, str):
            content_list.append({"type": "text", "text": {self.user_msg}})

        for im in self.images:
            assert isinstance(im, GPTImage)
            content_list.append(im.gen_msg())

        return GPTMessage(
            role=GPTRole.USER,
            content=content_list
        )


class GenGPTRequest(BaseModel):
    """Represents a GPT Request."""

    id: int = Field(
        default_factory=lambda: Incrementer.get(GenGPTRequest),
        description="Request ID",
        exclude=True)
    model: str = Field(
        default_factory=lambda: Config.GPT_MODEL,
        description="GPT model")
    messages: List[GPTMessage] = Field(
        default_factory=list, description="Messages")
    response_format: Dict[str, str] = Field(
        default_factory=lambda: {"type": "json_object"},
        description="Response format")

    @classmethod
    def create_from_model(cls, input_data: Union[BaseModel],
                          output_model: BaseModel,
                          custom_msg: Optional[str] = "",
                          images: Optional[Union[ImageList, GPTImage]] = None
                          ):
        """ Generate a Chat GPT message based on an input/output models.

        Args:
            input_data (BaseModel): pydantic model of inputs.
            output_model (BaseModel): expected pydantic model of outputs.
            custom_msg (Optional[str]): additional message to include in system message.
            images (Optional[List[str]]): 

        """
        logger.debug("Creating GenGPTRequest for QARequestPD.")

        system_instruction = get_instruction(input_data,
                                             output_model,
                                             custom_msg,
                                             images)
        if isinstance(images, GPTImage):
            images = ImageList(images=[images])

        messages = [GPTMessage(
            role=GPTRole.SYSTEM,
            content=system_instruction
        )]
        if isinstance(images, ImageList):
            messages.append(images.gen_gpt_message())
        else:
            messages.append(
                GPTMessage(
                    role=GPTRole.USER,
                    content=input_data.model_dump_json()))
        return cls(messages=messages)

    def gpt_request(self) -> 'GenGPTRequest':
        """Create GPTMessages for CaseInfoPD."""
        logger.debug("Creating GenGPTRequest for QARequestPD.")
        return GenGPTRequest(
            messages=self.messages,
            response_format=self.response_format
        )

    def get_request_params(self) -> Dict[str, str]:
        """Get Chat-Completion request parameters."""
        return {
            "model": self.model,
            "messages": [m.model_dump_json() for m in self.messages],
            "response_format": self.response_format
        }

    def add_error_message(self, resp: GenResponse):
        """Add error messages to the GenGPTRequest chain.

        Only the last assistant message will be used in the event of multiple
        failures to avoid context limitations, and keep the original user
        message near the top of the chain. Therefore, the message list will
        consist of:

        1. system: original system instructions.
        2. user: original user message.
        3. assistant message: assistant message with error.
        4. user: detailed overview of validation errors.
        """
        if len(resp.errors) == 0:
            return

        # Re-initialize the message list with system message and user message
        self.messages = self.messages[:2]
        self.messages.append(resp.assistant_message)

        # Dump the error messages to a single string.
        errs = "\n".join([err.model_dump_json() for err in resp.errors])
        user_msg = (
            "An error occurred trying to load your response into a pydantic"
            "model. The following are a list of specific errors that occurred:"
            f"{errs}"
            "Please review the errors and schema in the system instructions,"
            " to ensure the response is formatted correctly.")
        self.messages.append(GPTMessage(
            role="user",
            content=user_msg))

    async def async_request(self, output_model: BaseModel) -> GenResponse:
        """Send asynchronous request using OpenAI client."""
        error_count = 0
        logger.debug(f"async_request: sending async request {self.id}")

        while error_count < Config.RETRY_ATTEMPTS:
            try:
                resp = await OPENAI_CLIENT.chat.completions.create(
                    **self.get_request_params())

                # Avoid rate limiting
                await asyncio.sleep(Config.SLEEP_TIME)

                # Validate the response
                dd_resp = GenResponse.load_data(resp, output_model)

                if len(dd_resp.errors) > 0:
                    if dd_resp.gpt.finish_reason_id == 'content_filter':
                        print("ERRRRRRRRRRRRRROR")
                        print(dd_resp)
                        break

                    error_count += 1
                    self.add_error_message(dd_resp)
                else:
                    return dd_resp
            except Exception as e:
                error_count += 1
                logger.error(f"async_request: error {error_count} {e}")


if __name__ == "__main__":
   pass