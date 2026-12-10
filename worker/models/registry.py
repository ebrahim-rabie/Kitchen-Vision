from typing import Protocol

from worker.pipeline.frame_types import Frame, PersonObservation, UtensilObservation


class PersonPPEModel(Protocol):
    version: str

    def predict(self, frame: Frame) -> list[PersonObservation]: ...


class UtensilModel(Protocol):
    version: str

    def predict(self, frame: Frame) -> list[UtensilObservation]: ...


class ModelRegistry:
    def __init__(self, person_model: PersonPPEModel, utensil_model: UtensilModel) -> None:
        self.person_model = person_model
        self.utensil_model = utensil_model
