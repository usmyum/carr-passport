from pydantic import BaseModel, Field


class AccountDeletion(BaseModel):
    password: str = Field(description="Your current password, to confirm")
