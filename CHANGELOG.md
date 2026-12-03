# Changelog

All notable changes to this project will be documented in this file.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
This project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html). While the
version is still `0.x`, the public API should be considered initial development; after `1.0.0`,
the policy below applies strictly.

## Versioning policy

| Change type                                                                                                   | Version bump |
|---------------------------------------------------------------------------------------------------------------|--------------|
| Breaking change to `AlpacaClientFactory`, `AlpacaCredentials`, HTTP helpers, REST helpers, or WebSocket/SSE public API | MAJOR        |
| Breaking change to the generated API surface (renamed/removed class or method)                                | MAJOR        |
| New backward-compatible public functionality, endpoint coverage, or model coverage                            | MINOR        |
| Bug fix, dependency update, or preprocessing fix                                                              | PATCH        |

`markets.alpaca.client.sse.internal` is implementation-only, is omitted from published Javadocs and
API compatibility checks, and is not covered by this compatibility policy. Other public types
remain covered regardless of an `.internal` package-name segment unless documented otherwise.

---

## [Unreleased]

## [0.2.1] - 2026-12-03

### Breaking

Market Data:

- `StockApi` methods take a new optional `UUID endUserId` argument, sent as the `End-User-Id`
  header. Broker partners use it to report usage per end user. Existing calls need the extra
  argument; pass `null` to keep the previous behavior.
- `StockTradesRequest` gained an `endUserId` component. Code that calls its canonical constructor
  must be updated. The builder is unaffected.
- `CryptoTrade` and `StockTrade` take `CryptoTakerSide` and `StockTradeUpdate` enums instead of
  `String` for `tks` and `u`.

Trading:

- `ClockApi` is removed. Use `CalendarApi` for `clock` and `legacyClock`.
- `AccountConfigurations.tradeConfirmEmail` and `TradingActivities.side` are enums instead of
  `String`.

Broker:

- `createTransferForAccount` on `AccountsApi` and `FundingApi` takes a third argument,
  `idempotencyKey` (`String`). Pass a unique UUID per transfer so retries don't create duplicates,
  or `null` to omit it. This applies to the `Async`, `Call`, and `WithHttpInfo` variants too.
- `FPSLInterest` (`customer`, `partner`) and `FPSLLoan` (`collateral`, `marketValue`) use
  `BigDecimal` instead of `Double`.
- `Portfolio.rebalancingConditions` is renamed to `rebalanceConditions` and is now a
  `List<RebalancingConditionsResponse>`. The portfolio update request is renamed the same way.
- Several `String` fields are now enums. Code that passes strings or compares them with `equals`
  must be updated:
  - CIP check results and statuses on `CIPDocument`, `CIPIdentity`, `CIPPhoto`, and `CIPWatchlist`
  - `AccountExtended.custodialAccountType`
  - `AccountCashInterestProgram.status` and `AccountFPSLItem.status`
  - `CreateTransferRequest.feePaymentMethod`
  - `KYCResults.summary`
  - `OwnerDocumentUploadRequest.mimeType`
  - `PatchV1AccountsAccountIdOnfidoSdkRequest.outcome`
  - `RebalancingConditions.type` and `subType`
  - `SkippedOrder.side`
- JSON validation now requires `account_id`, `created_at`, `id`, `portfolio_id`, and `trade_marker`
  on `PortfolioSubscription`, `interest` on `FPSLAnalyticsLoansResponse`, and
  `rebalance_conditions` on `Portfolio`.

### Added

Market Data:

- Generated `StockV3Api` for the v3 stock endpoints: bars, quotes, trades, snapshots, and their
  latest-value variants.
- `StockV3HistoricalFeed` and `StockV3LatestFeed` gain `euroctp`, `xetr`, `xhkg`, `xlon`, and
  `xsau`.

Broker:

- `FundingApi.createIncomingWire` simulates an incoming wire (`POST /v1/testing/incoming_wires`).
- `TradeMarker` (`discretionary`, `unsolicited`), exposed as `PortfolioSubscription.tradeMarker`.
- `Identification` model and `Identity.identifications`.
- `TradeUpdateEventV2Leg.commission`.
- `RebalancingConditionsResponse` model, returned by `Portfolio.getRebalanceConditions()`.
- `TokenizationRequest` accepts `account` and `issuerAccount` again. Both are `@Deprecated`; use
  `clientAccountId` and `clientExternalAccountId`. `TokenizationMintCallback` and
  `TokenizationRedeemRequest` accept `clientId` again.
- New enum values, including six `AgreementType` values and new `TaxIdType` values.
- `TokenizationIssuer` `bitget` and `robinhood`, on Broker and Trading.

Trading:

- `OrderStatus.PENDING_REVIEW` (`pending_review`).
- `AccountConfigurations` trade-confirm-email options `all` and `none`.

### Changed

- Generated nested enums implement `Serializable`.
- Updated `commons-lang3` to 3.22.0.

## [0.2.0] - 2026-11-10

### Breaking

Market Data API update ([#122](https://github.com/alpacahq/alpaca-java/pull/122)):

- The generated `sort` parameter on `StockApi`, `CryptoApi`, `OptionApi`, and `CorporateActionsApi`
  changed from `String` to `Sort`. Pass `Sort.ASC` or `Sort.DESC`.

Broker and Trading API updates ([#90](https://github.com/alpacahq/alpaca-java/pull/90)):

- Broker `EventsApi.suscribeToAccountStatusSSE` is now `subscribeToAccountStatusSSE`, including
  the `Call`, `WithHttpInfo`, and `Async` variants.
  `BrokerEventsSseClient.subscribeToAccountStatus` calls the corrected method; its own signature
  is unchanged.
- Broker `IraApi.listIRAExcessContritbutions` is now `listIRAExcessContributions`, including the
  same variants.
- Trading `PositionsApi.deleteAllOpenPositions` returns `List<PositionClosedResponse>` instead of
  `List<PositionClosedReponse>`. The misspelled type is removed.
- `getEasyToBorrow()` is removed from Broker `Asset` and Trading `Assets`. Use `getBorrowStatus()`.
- Broker and Trading `OptionContract` JSON validation now requires `ppind`.
- Broker and Trading `CommonFixedIncomeInterestActivityV2` JSON validation now requires
  `interest_type`.
- Broker SSE keeps its public `eventSource()` method, but the returned object is now a
  request/cancel compatibility facade rather than OkHttp's live implementation. Prefer
  `BrokerSseSubscription.close()`.
- Broker SSE callbacks are serialized and backpressured instead of fire-and-forget. Lifecycle
  completion is independent from terminal listener delivery. Review callback-heavy applications
  before upgrading.

Broker, Trading, and Market Data API updates
([#120](https://github.com/alpacahq/alpaca-java/pull/120)):

- Broker `AccountsApi.getAccountActivities` and `getAccountActivitiesByType`, and Trading
  `AccountActivitiesApi.getAccountActivities` and `getAccountActivitiesByActivityType`, take
  `ActivityTypeFilter` instead of `ActivityType` or `String`.
- Broker `PortfolioRun.getType()` and `getInitiatedFrom()` return `PortfolioRunType` and
  `PortfolioRunInitiator`. The nested `TypeEnum` and `InitiatedFromEnum` are removed.
- Broker and Trading `PositionClosedResponse.getBody()` returns `PositionClosedResponseBody`
  instead of `Order`.
- Broker `StatusFundingEvent.getEntityType()` returns `EntityTypeEnum` instead of `UUID`.
- Market Data `StockApi` bar methods take `List<StockAdjustment>` for `adjustment` instead of
  `String`.
- `ActivityType.MISC` and `ActivityType.TRANS` are removed from Trading `ActivityType` and
  `NonTradeActivities`.

Further Broker, Trading, and Market Data API updates
([#99](https://github.com/alpacahq/alpaca-java/pull/99),
[#115](https://github.com/alpacahq/alpaca-java/pull/115)):

- Trading crypto-transfer creation is removed.
- Portfolio history uses a timeframe enum, string date bounds, and `List<Long>` timestamps. The
  Broker account id is a `UUID`.
- Broker JIT reports return a download URL for a selected report type. Rebalancing run and
  subscription lists use integer page tokens and limits.
- ACATS partial transfers and rebalancing portfolio weights are concrete models. Their generated
  union wrappers are removed, and transfer payloads require `type`.
- `TokenizationRequest` drops `account` and `issuerAccount`. Use `clientAccountId` and
  `clientExternalAccountId`. Broker mint and redeem requests drop `clientId`.
- VASP search requires `vasps`, and admin-action events require separate belongs-to and created-by
  fields. Activity side, the PTP exception flag, Broker beneficiaries, and some admin-action types
  use narrower types.

### Added

- Broker and Trading `FixedIncomeInterestType` (`coupon`, `accrued`), plus `interest_type`,
  `order_id`, and `parent_id` on fixed-income interest activities.
- `ppind` on Broker and Trading `OptionContract`.
- `tax_country` and `tax_rate` on Broker and Trading `DIVNRAActivityV2`.
- Broker `FundingWalletTransfer.getTotalAmount()`, and `fee_inclusive` on
  `CreateFundingWalletWithdrawalRequest`.
- `TokenizationIssuer.ONDO` and `TokenizationNetwork.HYPERCORE` on Broker and Trading.
- Typed, cancellable SSE clients for Trading account activities and Market Data corporate actions,
  with filters, bounded replay, resume cursors, reconnect policies, structured errors, and
  recoverable malformed-event reporting.
- A shared Java SSE lifecycle API with awaitable opening, connection metadata, completion state,
  resource limits, callback-executor configuration, and factory/top-level client access.
- Additive Broker SSE capabilities including structured failure and closure callbacks, optional
  reconnect, and asynchronous retrieval of one account-activity event.
- A `0.1.4` to `0.2.0` SSE migration guide and conservative Broker cancellation codemod.
- Broker agreement creation, FX trade activities, and ACATS admin-action events.
- Order group role, activity-event assets, tokenization transfer status, and additional exchange
  codes.
- Broker `subscribeToRebalancerEvents` SSE client for `GET /v2/events/rebalancer`, with
  `BrokerSseRebalancerOptions` (`lastEventId` is sent as `Last-Event-Id`) and the `RebalancerEvent`
  models.
- Broker `AccountDRIPRequest` and `AccountDRIPResponse`, plus `drip` on Broker account models.
- Trading and Broker `OpcaCGDActivityV2` and `ActivityTypeFilter`.

### Changed

- Broker SSE now uses the shared bounded transport while preserving its existing method signatures,
  one-connection default, and per-event malformed-payload handling. Applications can opt into
  reconnect through `AlpacaSseOptions`.
- Trading, Market Data, and Broker SSE report malformed events through `onEventFailure`, commit the
  skipped event ID as the resume cursor, and continue an otherwise healthy connection.
- `BrokerSseSubscription` implements the shared `AlpacaSseSubscription` interface while retaining
  its Broker-specific compatibility methods.
- Trading and Broker Activity V2 events use discriminant-aware decoding, preserve unknown envelope
  fields, and fail closed when a detail payload cannot be identified safely.
- The pinned Broker NTA operation now declares its actual `text/event-stream` media type, and
  generation checks verify every pinned SSE operation has an explicit handwritten support decision.
- `FEEActivityV2` no longer requires `parent_id`.

### Deprecated

- Broker `FundingWalletTransfer.getOriginalAmount()`. Use `getTotalAmount()` for the amount
  debited from the account.

### Fixed

- Trading and Broker `OPCA` activities with subtype `CGD.LTCG` or `CGD.STCG` decode to
  `OpcaCGDActivityV2`.

### Migration

- See [`MIGRATIONS.md`](MIGRATIONS.md) for the `0.1.4` → `0.2.0` guide and conservative codemod.

## [0.1.4] - 2026-09-23

### Breaking
Adopting upstream Broker account-creation schemas ([#83](https://github.com/alpacahq/alpaca-java/pull/83)):
- `AccountCreationRequest.getAccountType()` now returns `AccountCreationType` instead of `AccountType`.
- `enabled_assets` is now `List<EnabledAssetClass>` on `Account` and `AccountCreationRequest`
  (previously `List<AssetClass>`).

### Added
- Broker `AcatsApi` and ACATS transfer models
  ([#65](https://github.com/alpacahq/alpaca-java/pull/65)).
- Broker `AccountCreationType` / `EnabledAssetClass`, plus `entity_id` and `minor_identity` on
  account creation and `enabled_assets` on `AccountUpdateRequest`
  ([#83](https://github.com/alpacahq/alpaca-java/pull/83)).

## [0.1.3] - 2026-08-06

### Breaking
Adopting the upstream Broker and Trading documents, which are now OpenAPI 3.1.2 rather than 3.0.0,
changed two parts of the generated API surface.

- Broker `EventsApi.subscribeToFundingStatusSSE` now returns `List<StatusFundingEvent>`, and
  `BrokerEventsSseClient.subscribeToFundingStatus` emits `StatusFundingEvent`. The
  `SubscribeToFundingStatusSSE200ResponseInner` wrapper is removed; it only ever held a
  single-member union and now collapses to the member itself.
- Broker and Trading `OrderLeg.getLegs()` returns `Object` rather than `List<Object>`, and
  `addLegsItem` is gone. Upstream now declares the property as null-only, matching its existing
  documentation that legs are never nested beyond one level.

### Fixed
- Generated clients for OpenAPI 3.1 documents now compile and keep precise types:
  - A standalone `type: 'null'` schema became a `ModelNull` class the generator never emitted,
    breaking compilation. Null-only subschemas of `anyOf` / `oneOf` are left alone, since those
    are the idiomatic 3.1 spelling of "nullable" and already generate correctly.
  - A schema with `items` and no `type` is no longer read as an array, which had turned Broker
    `FundingWalletsApi.listFundingDetails` into a bare `Object`.
  - A `oneOf` of string enums is collapsed back into one enum, keeping Broker `JournalStatusFrom`
    and `TransferStatusFrom` as enums instead of `AbstractOpenApiSchema` wrappers.
  - Path-item parameters are inlined into each operation ahead of the operation's own parameters,
    which had otherwise duplicated Broker `createTransferForAccount`'s `account_id` into a second
    `accountId2` argument and reordered `getOrderByClientOrderIdForAccount`'s arguments.

## [0.1.2] - 2026-08-05

### Breaking
Adopting the current upstream OpenAPI documents renamed and removed parts of the generated API
surface relative to `0.1.1` (which generated from live specs at build time).

- Renamed Trading order request models: `PostOrderRequest`, `PostOrderRequestStopLoss`, and
  `PostOrderRequestTakeProfit` are now `CreateOrderRequest`, `CreateOrderRequestStopLoss`, and
  `CreateOrderRequestTakeProfit`.
- Replaced inline Trading response models with named schemas: `GetOptionsContracts200Response` is
  now `OptionContractsResponse`, and `GetV2CorporateActionsAnnouncements200ResponseInner` /
  `GetV2CorporateActionsAnnouncementsId200Response` are now `CorporateAnnouncement`.
- Changed the Trading `getV2CorporateActionsAnnouncements` `caTypes` parameter from `String` to
  `List<CorporateActionCaType>`.
- Renamed Broker model properties: `BatchJournalRequest.description` is now `correspondent`, and
  `DailyTradingLimit.getDailyNetLimitInUse()` is now `getInUseLimit()`.
- Removed the superseded Broker `TradeUpdateEvent` model; use `TradeUpdateEventV2`, which
  `BrokerEventsSseClient.subscribeToTradeEvents` already emits.
- Removed Market Data endpoints no longer published upstream: `FixedIncomeApi`, `IndexApi`,
  `CryptoPerpetualFuturesApi`, and their response models.
- Added an `orderId` parameter to every Trading `AccountActivitiesApi.getAccountActivities` and
  `getAccountActivitiesByActivityType` overload, which widens the generated method signatures.

### Added
- Market Data corporate-action event models (`CorporateActionEvent` and its per-event variants).
- Broker and Trading activity models `FixedIncomeInterestActivityV2`,
  `CommonFixedIncomeInterestActivityV2`, `DIVWHActivityV2`, `MEMActivityV2`, and `OCTActivityV2`,
  plus Broker `JournalStatusFrom` / `TransferStatusFrom`.
- Broker `DailyTradingLimit` properties `cash_held`, `correspondent`, `executed_buys`,
  `executed_sells`, `open_buys`, and `open_sells`.

## [0.1.1] - 2026-07-16

### Added
- Initial release of the Alpaca Java client SDK.
- Generated REST API clients for Alpaca Trading, Market Data, and Broker APIs.
- Authenticated client factories and shared HTTP, pagination, and asynchronous helper utilities.
- WebSocket streaming clients for stocks, crypto, news, and trading updates.
- Broker trade-event SSE support.
- Type-safe monetary values using `BigDecimal` in handwritten streaming models.
- Examples for REST, streaming, and broker workflows.
- Maven Central publishing with source and Javadoc artifacts.
