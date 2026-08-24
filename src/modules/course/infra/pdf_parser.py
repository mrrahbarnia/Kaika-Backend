# from collections.abc import Callable
# from dataclasses import dataclass


# @dataclass(frozen=True, kw_only=True)
# class ParsedOption:
#     text: str
#     is_correct: bool


# @dataclass(frozen=True, kw_only=True)
# class ParsedQuestion:
#     prompt: str
#     difficulty: str
#     page_number: int | None
#     options: tuple[ParsedOption, ParsedOption, ParsedOption, ParsedOption]


# PdfParser = Callable[[str], tuple[ParsedQuestion, ...]]


# class UnsupportedPdfParser(ValueError):
#     pass


# class PdfContentError(ValueError):
#     """A non-retryable mismatch between a PDF and its selected parser."""


# class PdfParserRegistry:
#     """Code-owned parser registry. It intentionally starts empty."""

#     def __init__(self) -> None:
#         self._parsers: dict[str, PdfParser] = {}

#     @property
#     def supported_versions(self) -> tuple[str, ...]:
#         return tuple(sorted(self._parsers))

#     def register(self, version: str, parser: PdfParser) -> None:
#         normalized = version.strip()
#         if not normalized or normalized in self._parsers:
#             raise ValueError("PDF parser version must be non-empty and unique")
#         self._parsers[normalized] = parser

#     def parser(self, version: str) -> PdfParser:
#         try:
#             return self._parsers[version]
#         except KeyError as error:
#             raise UnsupportedPdfParser("unsupported PDF parser version") from error


# PDF_PARSERS = PdfParserRegistry()
