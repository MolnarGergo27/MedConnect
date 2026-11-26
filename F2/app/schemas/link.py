from pydantic import BaseModel

class LinkObject(BaseModel):
    href: str
    method: str = "GET"