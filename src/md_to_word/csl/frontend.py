import os

from lxml import etree

from . import LOCALES_PATH
from .formatter import segments
from . import (
    model_base,
    model_dates,
    model_groups,
    model_labels,
    model_layout,
    model_names,
    model_numbers,
    model_rendering,
    model_sorting,
    model_text,
)
from .model_base import CitationStylesElement
from .source import CitationItem
from md_to_word.utils.xml import parse_xml_tree, xml_parser


# Importing these modules registers every concrete CSL element class. Keep this
# explicit: the XML parser discovers classes through CitationStylesElement.__subclasses__(),
# and there is no compatibility facade that silently imports them on our behalf.
_ELEMENT_MODULES = (
    model_base,
    model_dates,
    model_groups,
    model_labels,
    model_layout,
    model_names,
    model_numbers,
    model_rendering,
    model_sorting,
    model_text,
)


class CitationStylesXML:
    def __init__(self, f):
        lookup = etree.ElementNamespaceClassLookup()
        namespace = lookup.get_namespace('http://purl.org/net/xbiblio/csl')
        namespace[None] = CitationStylesElement
        namespace.update(dict([(cls.__name__.replace('_', '-').lower(), cls)
                               for cls in CitationStylesElement.__subclasses__()]))

        self.parser = xml_parser(
            remove_comments=True, encoding='UTF-8', element_class_lookup=lookup,
        )
        self.xml = parse_xml_tree(f, parser=self.parser)
        self.root = self.xml.getroot()


class CitationStylesLocale(CitationStylesXML):
    def __init__(self, locale):
        locale_path = os.path.join(LOCALES_PATH, f'locales-{locale}.xml')
        try:
            super().__init__(locale_path)
        except OSError:
            raise ValueError(f"'{locale}' is not a known locale") from None


class CitationStylesStyle(CitationStylesXML):
    def __init__(self, style, locale=None):
        if not isinstance(style, str):
            style_src = style
        elif os.path.exists(style):
            style_src = style
        else:
            raise ValueError(f"'{style}' is not a known style")

        try:
            super().__init__(style_src)
        except OSError:
            raise ValueError(f"'{style}' is not a known style") from None
        if locale is None:
            locale = self.root.get('default-locale', 'en-US')
        self.root.set_locale_list(locale)

    def render_citation(self, citation, cites, callback=None):
        return self.root.citation.render(citation, cites, callback)

    def render_bibliography(self, citation_items):
        return self.root.bibliography.render(citation_items)


class CitationStylesBibliography:
    def __init__(self, style, source, formatter=segments):
        self.style = style
        self.source = source
        self.formatter = self.style.root.formatter = formatter
        self.keys = []
        self.items = []
        self._cites = []

    def register(self, citation, callback=None):
        citation.bibliography = self
        for item in citation.cites:
            if item.key in self.source:
                if item.key not in self.keys:
                    self.keys.append(item.key)
                    # `locator` / `prefix` / `suffix` belong to a citation, not
                    # to the bibliography entry. Styles such as Chicago branch
                    # on `variable="locator"`; reusing the citation item here
                    # would print the page locator in place of the article's
                    # page range.
                    entry = CitationItem(item.key)
                    entry.citation = citation
                    self.items.append(entry)
            elif callback is not None:
                callback(item)

    def cite(self, citation, callback):
        return self.style.render_citation(citation, self._cites, callback)

    def bibliography(self):
        return self.style.render_bibliography(self.items)
