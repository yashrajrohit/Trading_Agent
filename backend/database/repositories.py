"""
Data Access Object (DAO) Repositories for SQLite database operations.
Provides transactional methods for stocks, fundamentals, statements, and quality logs.
"""

from datetime import datetime, date
from typing import List, Optional, Dict, Any
from sqlalchemy.orm import Session
from sqlalchemy import select, and_, desc
from backend.database.models import (
    Stock,
    IndexMembership,
    CompanyFundamental,
    AnnualFinancialStatement,
    QuarterlyFinancialStatement,
    DataQualityLog,
    CollectionRun,
    DataSourceMetadata,
)
from backend.utils.logger import get_logger

logger = get_logger("repositories")


class StockRepository:
    """Repository for Stock and Index Membership entities."""

    @staticmethod
    def upsert_stock(session: Session, symbol: str, nse_symbol: str, company_name: str,
                     isin: Optional[str] = None, industry: Optional[str] = None,
                     sector: Optional[str] = None, is_active: bool = True) -> Stock:
        stock = session.get(Stock, symbol)
        now = datetime.utcnow()
        if not stock:
            stock = Stock(
                symbol=symbol,
                nse_symbol=nse_symbol,
                company_name=company_name,
                isin=isin,
                industry=industry,
                sector=sector,
                is_active=is_active,
                created_at=now,
                updated_at=now,
            )
            session.add(stock)
        else:
            stock.company_name = company_name or stock.company_name
            if isin:
                stock.isin = isin
            if industry:
                stock.industry = industry
            if sector:
                stock.sector = sector
            stock.is_active = is_active
            stock.updated_at = now
        session.flush()
        return stock

    @staticmethod
    def sync_index_membership(session: Session, index_name: str, constituent_symbols: List[str],
                              source: str, effective_date: Optional[date] = None) -> int:
        """
        Sync index membership without deleting historical membership.
        Marks removed constituents as is_active=False with left_date.
        Adds or activates current constituents.
        """
        now = datetime.utcnow()
        eff_date = effective_date or now.date()

        # Fetch existing active memberships for this index
        stmt = select(IndexMembership).where(
            and_(IndexMembership.index_name == index_name, IndexMembership.is_active.is_(True))
        )
        current_active = {m.symbol: m for m in session.scalars(stmt).all()}

        # 1. Deactivate those no longer in constituent list
        for sym, mem in current_active.items():
            if sym not in constituent_symbols:
                mem.is_active = False
                mem.left_date = eff_date

        # 2. Add or reactivate constituents
        count = 0
        for sym in constituent_symbols:
            if sym in current_active:
                # Already active, touch retrieval
                current_active[sym].retrieved_at = now
            else:
                new_mem = IndexMembership(
                    index_name=index_name,
                    symbol=sym,
                    is_active=True,
                    joined_date=eff_date,
                    source=source,
                    retrieved_at=now,
                )
                session.add(new_mem)
            count += 1
        session.flush()
        return count

    @staticmethod
    def get_active_constituents(session: Session, index_name: str) -> List[Stock]:
        """Fetch active constituent stocks for the given index."""
        stmt = (
            select(Stock)
            .join(IndexMembership, Stock.symbol == IndexMembership.symbol)
            .where(
                and_(
                    IndexMembership.index_name == index_name,
                    IndexMembership.is_active.is_(True),
                )
            )
            .order_by(Stock.symbol)
        )
        return list(session.scalars(stmt).all())

    @staticmethod
    def get_stock(session: Session, symbol: str) -> Optional[Stock]:
        return session.get(Stock, symbol)


class FundamentalRepository:
    """Repository for Company Fundamentals snapshots."""

    @staticmethod
    def save_fundamentals(session: Session, symbol: str, data: Dict[str, Any]) -> CompanyFundamental:
        """Store a fundamental snapshot for a company."""
        # Ensure stock exists
        stock = session.get(Stock, symbol)
        if not stock:
            # Create a placeholder if not already registered
            stock = Stock(
                symbol=symbol,
                nse_symbol=data.get("nse_symbol") or symbol.replace(".NS", ""),
                company_name=data.get("company_name", symbol),
                is_active=True,
            )
            session.add(stock)
            session.flush()

        fundamental = CompanyFundamental(
            symbol=symbol,
            retrieved_at=data.get("retrieved_at") or datetime.utcnow(),
            company_name=data.get("company_name"),
            sector=data.get("sector"),
            industry=data.get("industry"),
            website=data.get("website"),
            country=data.get("country"),
            market_cap=data.get("market_cap"),
            currency=data.get("currency", "INR"),
            exchange=data.get("exchange"),
            business_description=data.get("business_description"),
            trailing_pe=data.get("trailing_pe"),
            forward_pe=data.get("forward_pe"),
            price_to_book=data.get("price_to_book"),
            peg_ratio=data.get("peg_ratio"),
            eps=data.get("eps"),
            enterprise_value=data.get("enterprise_value"),
            enterprise_to_ebitda=data.get("enterprise_to_ebitda"),
            return_on_equity=data.get("return_on_equity"),
            return_on_assets=data.get("return_on_assets"),
            profit_margin=data.get("profit_margin"),
            operating_margin=data.get("operating_margin"),
            gross_margin=data.get("gross_margin"),
            total_debt=data.get("total_debt"),
            total_cash=data.get("total_cash"),
            debt_to_equity=data.get("debt_to_equity"),
            current_ratio=data.get("current_ratio"),
            quick_ratio=data.get("quick_ratio"),
            free_cash_flow=data.get("free_cash_flow"),
            revenue_growth=data.get("revenue_growth"),
            earnings_growth=data.get("earnings_growth"),
            quarterly_revenue_growth=data.get("quarterly_revenue_growth"),
            quarterly_earnings_growth=data.get("quarterly_earnings_growth"),
            dividend_yield=data.get("dividend_yield"),
            payout_ratio=data.get("payout_ratio"),
            annual_dividend_rate=data.get("annual_dividend_rate"),
            raw_info_json=data.get("raw_info_json"),
        )
        session.add(fundamental)
        session.flush()
        return fundamental

    @staticmethod
    def get_latest_fundamentals(session: Session, symbol: str) -> Optional[CompanyFundamental]:
        """Retrieve most recent fundamental snapshot for a symbol."""
        stmt = (
            select(CompanyFundamental)
            .where(CompanyFundamental.symbol == symbol)
            .order_by(desc(CompanyFundamental.retrieved_at))
            .limit(1)
        )
        return session.scalar(stmt)

    @staticmethod
    def get_all_latest_fundamentals(session: Session, symbols: Optional[List[str]] = None) -> List[CompanyFundamental]:
        """Retrieve latest fundamentals for a list of symbols or active universe."""
        subquery = (
            select(
                CompanyFundamental.symbol,
                CompanyFundamental.id,
                CompanyFundamental.retrieved_at,
            )
            .order_by(CompanyFundamental.symbol, desc(CompanyFundamental.retrieved_at))
        )
        # Using simple query and grouping in python or filter
        stmt = select(CompanyFundamental).order_by(desc(CompanyFundamental.retrieved_at))
        if symbols:
            stmt = stmt.where(CompanyFundamental.symbol.in_(symbols))
        all_records = session.scalars(stmt).all()
        
        # Deduplicate to latest record per symbol
        latest_map: Dict[str, CompanyFundamental] = {}
        for r in all_records:
            if r.symbol not in latest_map:
                latest_map[r.symbol] = r
        return list(latest_map.values())


class FinancialStatementRepository:
    """Repository for Annual and Quarterly Financial Statements."""

    @staticmethod
    def save_statement_records(session: Session, records: List[Dict[str, Any]], is_quarterly: bool = False) -> int:
        """
        Bulk upsert financial statement line items.
        """
        model_cls = QuarterlyFinancialStatement if is_quarterly else AnnualFinancialStatement
        count = 0
        now = datetime.utcnow()

        for rec in records:
            stmt = select(model_cls).where(
                and_(
                    model_cls.symbol == rec["symbol"],
                    model_cls.statement_type == rec["statement_type"],
                    model_cls.period_ending == rec["period_ending"],
                    model_cls.metric_name == rec["metric_name"],
                )
            )
            existing = session.scalar(stmt)
            if existing:
                existing.metric_value = rec.get("metric_value")
                existing.currency = rec.get("currency", "INR")
                existing.retrieved_at = rec.get("retrieved_at") or now
            else:
                new_item = model_cls(
                    symbol=rec["symbol"],
                    statement_type=rec["statement_type"],
                    period_ending=rec["period_ending"],
                    metric_name=rec["metric_name"],
                    metric_value=rec.get("metric_value"),
                    currency=rec.get("currency", "INR"),
                    retrieved_at=rec.get("retrieved_at") or now,
                )
                session.add(new_item)
            count += 1
        session.flush()
        return count

    @staticmethod
    def get_statements(session: Session, symbol: str, statement_type: str,
                       is_quarterly: bool = False) -> List[Any]:
        """Fetch statements for a given symbol and statement type."""
        model_cls = QuarterlyFinancialStatement if is_quarterly else AnnualFinancialStatement
        stmt = (
            select(model_cls)
            .where(
                and_(
                    model_cls.symbol == symbol,
                    model_cls.statement_type == statement_type,
                )
            )
            .order_by(desc(model_cls.period_ending), model_cls.metric_name)
        )
        return list(session.scalars(stmt).all())


class DataQualityRepository:
    """Repository for Data Quality and Validation Logs."""

    @staticmethod
    def log_quality_check(session: Session, symbol: str, dataset_type: str, status: str,
                          missing_fields: Optional[str] = None, issue_details: Optional[str] = None,
                          last_data_timestamp: Optional[datetime] = None) -> DataQualityLog:
        log = DataQualityLog(
            symbol=symbol,
            check_date=datetime.utcnow(),
            dataset_type=dataset_type,
            status=status,
            missing_fields=missing_fields,
            issue_details=issue_details,
            last_data_timestamp=last_data_timestamp,
        )
        session.add(log)
        return log

    @staticmethod
    def get_latest_quality_report(session: Session, symbol: str) -> List[DataQualityLog]:
        """Retrieve most recent validation record for each dataset type for a symbol."""
        stmt = (
            select(DataQualityLog)
            .where(DataQualityLog.symbol == symbol)
            .order_by(desc(DataQualityLog.check_date))
        )
        records = session.scalars(stmt).all()
        latest: Dict[str, DataQualityLog] = {}
        for r in records:
            if r.dataset_type not in latest:
                latest[r.dataset_type] = r
        return list(latest.values())


class CollectionRunRepository:
    """Repository for Tracking Execution Runs."""

    @staticmethod
    def start_run(session: Session, run_id: str, task_name: str, universe: str, total_symbols: int) -> CollectionRun:
        run = CollectionRun(
            run_id=run_id,
            task_name=task_name,
            universe=universe,
            started_at=datetime.utcnow(),
            total_symbols=total_symbols,
            status="RUNNING",
        )
        session.add(run)
        return run

    @staticmethod
    def finish_run(session: Session, run_id: str, successful: int, partial: int,
                   failed: int, records_count: int, status: str, error_summary: Optional[str] = None) -> Optional[CollectionRun]:
        stmt = select(CollectionRun).where(CollectionRun.run_id == run_id)
        run = session.scalar(stmt)
        if run:
            now = datetime.utcnow()
            run.finished_at = now
            run.duration_seconds = (now - run.started_at).total_seconds()
            run.successful_symbols = successful
            run.partial_symbols = partial
            run.failed_symbols = failed
            run.records_count = records_count
            run.status = status
            run.error_summary = error_summary
        return run

    @staticmethod
    def get_latest_runs(session: Session, limit: int = 10) -> List[CollectionRun]:
        stmt = select(CollectionRun).order_by(desc(CollectionRun.started_at)).limit(limit)
        return list(session.scalars(stmt).all())
