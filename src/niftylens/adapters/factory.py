"""Factory for instantiating market data adapters."""

from niftylens.adapters.base import BaseDataSourceAdapter
from niftylens.common.exceptions import ProviderNotFoundError


class AdapterFactory:
    """Registry and factory for market data source adapters."""

    _registry: dict[str, type[BaseDataSourceAdapter]] = {}

    @classmethod
    def _init_default_registry(cls) -> None:
        if not cls._registry:
            from niftylens.adapters.synthetic import SyntheticAdapter
            from niftylens.adapters.yahoo import YahooFinanceAdapter

            cls._registry = {
                "SYNTHETIC": SyntheticAdapter,
                "YAHOO_FINANCE": YahooFinanceAdapter,
                "YAHOO": YahooFinanceAdapter,
            }

    @classmethod
    def register(cls, name: str, adapter_cls: type[BaseDataSourceAdapter]) -> None:
        """Register a new adapter class under a provider identifier."""
        cls._init_default_registry()
        cls._registry[name.upper()] = adapter_cls

    @classmethod
    def get_adapter(cls, name: str, **kwargs) -> BaseDataSourceAdapter:
        """Instantiate an adapter by provider name.

        Args:
            name: Provider name (e.g. 'SYNTHETIC', 'YAHOO_FINANCE').
            **kwargs: Keyword arguments passed to adapter constructor.

        Raises:
            ProviderNotFoundError: If provider name is unregistered.
        """
        cls._init_default_registry()
        key = name.upper()
        if key not in cls._registry:
            raise ProviderNotFoundError(
                f"Data provider '{name}' is not registered. "
                f"Available providers: {list(cls._registry.keys())}"
            )
        return cls._registry[key](**kwargs)
