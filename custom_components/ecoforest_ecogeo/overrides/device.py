from dataclasses import dataclass, field


@dataclass
class EcoGeoDevice:
    is_supported: bool
    model_name: str

    state: dict[str, any] | None = None
    attributes: dict[str, dict] = field(default_factory=dict)  # extra state attributes per entity key
    unavailable: set[str] = field(default_factory=set)  # keys whose registers could not be read

    @classmethod
    def build(cls, model_name: str, data: dict[str, any], attributes: dict[str, dict] | None = None,
              unavailable: set[str] | None = None):  # -> EcoGeoDevice:

        return EcoGeoDevice(
            is_supported=True,
            model_name=model_name,
            state=data,
            attributes=attributes or {},
            unavailable=unavailable or set(),
        )
