"""lxml 元素基类、根元素与 locale 术语查询。

所有具体 CSL 元素仍直接继承 `CitationStylesElement`，使 XML 解析器可以继续通过
`CitationStylesElement.__subclasses__()` 自动注册命名空间元素类。
"""

import unicodedata

from lxml import etree

from . import LANGUAGE_NAMES, PRIMARY_DIALECTS
from .model_context import (
    BLOCK_MODE,
    LANG_KEY,
    Block,
    _ANY_GENDER,
    _ancestor,
    _term_forms,
    item_language,
)
from .string import MixedString, String


class SomewhatObjectifiedElement(etree.ElementBase):
    nsmap = {'cs': 'http://purl.org/net/xbiblio/csl',
             'xml': 'http://www.w3.org/XML/1998/namespace'}

    def __getattr__(self, name):
        return self.find('cs:' + name, self.nsmap)


class CitationStylesElement(SomewhatObjectifiedElement):
    _default_options = {
                        # global options
                        'initialize-with-hyphen': 'true',
                        'page-range-format': None,
                        'demote-non-dropping-particle': 'display-and-sort',

                        # inheritable name(s) options
                        'and': None,
                        'delimiter-precedes-et-al': 'contextual',
                        'delimiter-precedes-last': 'contextual',
                        'et-al-min': 0,
                        'et-al-use-first': 1,
                        'et-al-subsequent-min': 0,
                        'et-al-subsequent-use-first': 1,
                        'et-al-use-last': 'false',
                        'initialize-with': None,
                        'name-as-sort-order': None,
                        'sort-separator': ', ',

                        'name-form': 'long',
                        'name-delimiter': ', ',
                        'names-delimiter': ''}

    def get_root(self):
        return self.getroottree().getroot()

    def xpath_search(self, expression):
        """带缓存的 XPath。

        样式树解析之后不再改动，查询（term、macro、date-part、子元素）结果都是固定的；
        lxml 每次重新求值要几十微秒，一次导出会问上万次。缓存挂在文档根上：lxml 只有
        在 Python 还引用着代理对象时才复用同一个代理，挂在元素自己身上会在代理回收后
        丢掉；以元素为键顺带把代理钉住。不同的样式副本各有各的树，互不影响。
        """
        root = self.get_root()
        cache = root.__dict__.get('_xpath_cache')
        if cache is None:
            cache = root.__dict__['_xpath_cache'] = {}
        key = (self, expression)
        result = cache.get(key)
        if result is None:
            result = self.xpath(expression, namespaces=self.nsmap)
            cache[key] = result
        return result

    def get_option(self, name):
        return self.get(name, self._default_options[name])

    def get_macro(self, name):
        expression = f"cs:macro[@name='{name}'][1]"
        return self.get_root().xpath_search(expression)[0]

    def get_layout(self):
        layout = _ancestor(self, 'layout', include_self=True)
        if layout is None:
            raise IndexError('no enclosing layout')
        return layout

    def get_formatter(self):
        if isinstance(self.get_root(), Locale):
            return self.get_root().style.formatter
        else:
            return self.get_root().formatter

    def preformat(self, text):
        return self.get_formatter().preformat(text)

    def unicode_character(self, name):
        return self.preformat(unicodedata.lookup(name))

    def render(self, *args, **kwargs):
        return self._blockify(self.markup(self.process(*args, **kwargs)))

    def _blockify(self, value):
        """`display="block"` 的值打上标记，交给父级在边界处断行。"""
        if (
            value is not None
            and BLOCK_MODE.get()
            and not isinstance(value, Block)
            and str(self.get('display', '')).lower() == 'block'
        ):
            return Block(value if isinstance(value, MixedString) else [value])
        return value

    def _locales_for(self, language):
        """Locale chain for one item, most specific first.

        The style's own locales keep their precedence; the document locale stays
        as fallback. A language missing from the chain (e.g. a French item in a
        Chinese paper) is loaded from the bundled locale files on demand.
        """
        root = self.get_root()
        locales = list(getattr(root, 'locales', ()) or ())
        language = str(language).replace('_', '-')
        base = language.split('-')[0].lower()

        def tag(locale):
            return (locale.get(LANG_KEY) or '').strip()

        # In-style `<locale>` elements have the style as parent; system locale
        # files are standalone roots. Style-level overrides must stay ahead of
        # the system locale for the item language (e.g. a generic `<locale>`
        # declaring the page-range delimiter as `-`).
        in_style = [locale for locale in locales if locale.getparent() is not None]
        system = [locale for locale in locales if locale.getparent() is None]

        def matches(locale):
            value = tag(locale)
            return bool(value) and (
                value.lower() == language.lower()
                or value.split('-')[0].lower() == base
            )

        preferred_in_style = [locale for locale in in_style if matches(locale)]
        generic_in_style = [locale for locale in in_style if not tag(locale)]
        preferred_system = [locale for locale in system if matches(locale)]
        rest = [locale for locale in locales
                if locale not in preferred_in_style
                and locale not in generic_in_style
                and locale not in preferred_system]
        if not preferred_system:
            extra = self._load_locale(language)
            if extra is not None:
                preferred_system = [extra]
        for group in (preferred_in_style, preferred_system):
            group.sort(key=lambda locale: 0 if tag(locale).lower() == language.lower() else 1)
        return preferred_in_style + generic_in_style + preferred_system + rest

    def _load_locale(self, language):
        root = self.get_root()
        cache = getattr(root, '_md2word_locale_cache', None)
        if cache is None:
            cache = {}
            root._md2word_locale_cache = cache
        key = language.lower()
        if key in cache:
            return cache[key]
        from .frontend import CitationStylesLocale

        code = language
        if '-' not in code:
            code = PRIMARY_DIALECTS.get(code.lower(), code)
        try:
            locale = CitationStylesLocale(code).root
        except (OSError, ValueError):
            cache[key] = None
            return None
        locale.style = root
        cache[key] = locale
        return locale

    def get_term(self, name, form=None, fallback_locale=True, zero_padded=False,
                 language=None, gender=None):
        if isinstance(self.get_root(), Locale):
            return self.get_root().get_term(
                name, form, zero_padded=zero_padded, gender=gender)
        else:
            locales = (self._locales_for(language) if language
                       else self.get_root().locales)
            if not fallback_locale and len(locales) > 1:
                main_locale = locales[0]
                main_lg = main_locale.attrib.get(LANG_KEY, None)
                if main_lg:
                    new_locales = [main_locale]
                    for locale in locales[1::]:
                        if locale.get(LANG_KEY, main_lg) == main_lg:
                            new_locales.append(locale)
                    locales = new_locales
            for candidate in _term_forms(form):
                for locale in locales:
                    try:
                        return locale.get_term(
                            name, candidate, zero_padded=zero_padded,
                            gender=gender)
                    except IndexError:
                        continue

    def get_plural_term(self, name, *args, **kwargs):
        """
        Return plural form of the term or empty string if no term found
        """
        if (term := self.get_term(name, *args, **kwargs)) is not None:
            return term.multiple
        return String('')

    def get_single_term(self, name, *args, **kwargs):
        """
        Return singular form of the term or empty string if no term found
        """
        if (term := self.get_term(name, *args, **kwargs)) is not None:
            return term.single
        return String('')

    def get_date(self, form):
        for locale in self.get_root().locales:
            try:
                return locale.get_date(form)
            except IndexError:
                continue

    def get_locale_option(self, name):
        root = self.get_root()
        if not hasattr(root, 'locales') or root.locales is None:
            # root element is Locale, not an iterable of Locales
            return root.get_option(name)
        for locale in root.locales:
            try:
                return locale.get_option(name)
            except IndexError:
                continue


# Top level elements

class Style(CitationStylesElement):
    def set_locale_list(self, output_locale):
        """Set up list of locales in which to search for localizable units"""
        from .frontend import CitationStylesLocale

        self.locales = []
        system_locales_added = set()

        def add_instyle_locale(locale):
            expr = (f'./cs:locale[@xml:lang="{locale}"]'
                    if locale else './cs:locale[not(@xml:lang)]')
            results = self.xpath_search(expr)
            if results:
                locale_element, = results
                self.locales.append(locale_element)

        def add_system_locale(locale):
            if locale not in system_locales_added:
                csl_locale = CitationStylesLocale(locale)
                self.locales.append(csl_locale.root)
                system_locales_added.add(locale)

        # 1) (in-style locale) chosen dialect
        add_instyle_locale(output_locale)
        # 2) (in-style locale) matching language
        language = output_locale.split('-')[0]
        add_instyle_locale(language)
        # 3) (in-style locale) no language set
        add_instyle_locale(None)
        # 4) (locale files) chosen or primary dialect
        if output_locale in LANGUAGE_NAMES:
            add_system_locale(output_locale)
        # 5) (locale files) fall back to primary language dialect
        if language in PRIMARY_DIALECTS:
            add_system_locale(PRIMARY_DIALECTS[language])
        # 6) (locale files) default locale (en-US)
        add_system_locale('en-US')
        for locale in self.locales:
            locale.style = self


class Locale(CitationStylesElement):
    _default_options = {'limit-day-ordinals-to-day-1': 'false',
                        'punctuation-in-quote': 'false'}

    def get_term(self, name, form=None, zero_padded=False, gender=None):
        # 序数按名词的性数取变体（法语 `1ᵉʳ` / `1ʳᵉ`）：先精确匹配，再退回中性。
        if gender in ('feminine', 'masculine'):
            attempts = [gender, None, _ANY_GENDER]
        else:
            attempts = [None, _ANY_GENDER]
        for attempt in attempts:
            expr = self._term_expr(name, form, zero_padded, attempt)
            try:
                return self.terms.xpath_search(expr)[0]
            except (AttributeError, IndexError):
                continue
        raise IndexError

    def _term_expr(self, name, form, zero_padded, gender):
        attributes = f"@name='{name}'"
        if form is not None:
            attributes += f" and @form='{form}'"
        else:
            attributes += ' and not(@form)'
        if zero_padded:
            attributes += " and not(@match='whole-number')"
            attributes += " and not(@match='last-two-digits')"
        if gender is not _ANY_GENDER:
            if gender is None:
                attributes += ' and not(@gender-form)'
            else:
                attributes += f" and @gender-form='{gender}'"
        return f'./cs:term[{attributes}]'

    def get_date(self, form):
        expr = f"./cs:date[@form='{form}']"
        return self.xpath_search(expr)[0]

    def get_option(self, name):
        options = self.find('cs:style-options', self.nsmap)
        if options is None:
            raise IndexError
        return options.get(name, self._default_options[name])

    def get_formatter(self):
        return self.style.formatter


class FormattingInstructions:
    def get_option(self, name):
        if name in self._default_options:
            return self.get(name, self._default_options[name])
        else:
            return self.get(name, self.get_root().get_option(name))

    def render(self, reference):
        raise NotImplementedError

    def layouts(self):
        return self.findall('cs:layout', self.nsmap)

    def default_layout(self):
        layouts = self.layouts()
        return next((layout for layout in layouts if not layout.get('locale')),
                    layouts[0] if layouts else None)

    def layout_for(self, item):
        """CSL-M: choose the layout whose `locale` matches the item language.

        GB/T's bilingual styles use one layout per language. Items without a
        language use the layout without a `locale` attribute.
        """
        language = item_language(item)
        if language:
            language = language.replace('_', '-').lower()
            base = language.split('-')[0]
            for layout in self.layouts():
                tag = (layout.get('locale') or '').lower()
                if tag and (tag == language or tag.split('-')[0] == base):
                    return layout
        return self.default_layout()


class Citation(FormattingInstructions, CitationStylesElement):
    _default_options = {
                        # disambiguation
                        'disambiguate-add-names': False,
                        'disambiguate-add-givenname': False,
                        'givenname-disambiguation-rule': 'all-names',
                        'disambiguate-add-year-suffix': False,

                        # citation collapsing
                        'collapse': None,
                        'cite-group-delimiter': None,
                        'year-suffix-delimiter': None,
                        'after-collapse-delimiter': None,

                        # note distance
                        'near-note-distance': 5}

    def render(self, citation, cites, callback):
        self.cites = cites
        return self.default_layout().render_citation(
            citation, callback, layout_for=self.layout_for)


class Bibliography(FormattingInstructions, CitationStylesElement):
    _default_options = {
                        # whitespace
                        'hanging-indent': False,
                        'second-field-align': None,
                        'line-spacing': 1,
                        'entry-spacing': 1,

                        # reference grouping
                        'subsequent-author-substitute': None}

    def render(self, citation_items):
        return self.default_layout().render_bibliography(
            citation_items, layout_for=self.layout_for)


# Locale elements

class Term(CitationStylesElement):
    @property
    def single(self):
        try:
            text = self.find('cs:single', self.nsmap).text
        except AttributeError:
            text = self.text
        text = self.preformat(text or '')
        return String(text)

    @property
    def multiple(self):
        try:
            text = self.find('cs:multiple', self.nsmap).text
        except AttributeError:
            text = self.text
        text = self.preformat(text or '')
        return String(text)
