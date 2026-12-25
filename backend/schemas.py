"""Request and response formats for the FurCast API."""
from pydantic import BaseModel, Field


class PetInput(BaseModel):
    """Details of one pet, using the same codes as the PetFinder.my dataset."""
    Type: int = Field(..., ge=1, le=2, description="1 = Dog, 2 = Cat")
    Name: str = Field("", description="Name of the pet (leave empty if it has no name)")
    Age: int = Field(..., ge=0, le=255, description="Age in months")
    Breed1: int = Field(..., ge=0, le=307, description="Primary breed ID (breed_labels.csv)")
    Breed2: int = Field(0, ge=0, le=307, description="Secondary breed ID, 0 if none")
    Gender: int = Field(..., ge=1, le=3, description="1 = Male, 2 = Female, 3 = Mixed (group)")
    Color1: int = Field(..., ge=1, le=7, description="Main colour ID (color_labels.csv)")
    Color2: int = Field(0, ge=0, le=7, description="Second colour ID, 0 if none")
    Color3: int = Field(0, ge=0, le=7, description="Third colour ID, 0 if none")
    MaturitySize: int = Field(..., ge=1, le=4, description="1 = Small, 2 = Medium, 3 = Large, 4 = Extra large")
    FurLength: int = Field(..., ge=1, le=3, description="1 = Short, 2 = Medium, 3 = Long")
    Vaccinated: int = Field(..., ge=1, le=3, description="1 = Yes, 2 = No, 3 = Not sure")
    Dewormed: int = Field(..., ge=1, le=3, description="1 = Yes, 2 = No, 3 = Not sure")
    Sterilized: int = Field(..., ge=1, le=3, description="1 = Yes, 2 = No, 3 = Not sure")
    Health: int = Field(..., ge=1, le=3, description="1 = Healthy, 2 = Minor injury, 3 = Serious injury")
    Quantity: int = Field(1, ge=1, le=20, description="Number of pets in the listing")
    Fee: float = Field(0, ge=0, description="Adoption fee in RM (0 = free)")
    State: int = Field(..., description="Malaysian state ID (state_labels.csv), e.g. 41326 = Selangor")
    VideoAmt: int = Field(0, ge=0, description="Number of videos")
    PhotoAmt: int = Field(0, ge=0, description="Number of photos")
    Description: str = Field("", description="Description of the pet")

    model_config = {
        "json_schema_extra": {
            "examples": [{
                "Type": 1, "Name": "Buddy", "Age": 24, "Breed1": 307, "Breed2": 0, "Gender": 1,
                "Color1": 1, "Color2": 2, "Color3": 0, "MaturitySize": 2, "FurLength": 1,
                "Vaccinated": 1, "Dewormed": 1, "Sterilized": 1, "Health": 1, "Quantity": 1,
                "Fee": 0, "State": 41326, "VideoAmt": 0, "PhotoAmt": 1,
                "Description": "Friendly adult dog, good with children.",
            }]
        }
    }


class PredictionOutput(BaseModel):
    """Result returned by POST /predict."""
    adoption_speed: int = Field(..., description="Predicted class, 0 (fastest) to 4 (slowest)")
    label: str = Field(..., description="Meaning of the predicted class")
    probabilities: dict[str, float] = Field(..., description="Probability of each class")
