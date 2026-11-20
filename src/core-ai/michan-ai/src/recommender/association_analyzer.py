from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass
from itertools import combinations
from typing import Any


@dataclass(frozen=True)
class AssociationRule:
    """
    Luật đồng xuất hiện dạng antecedents -> consequent trong cùng một phiên hành vi.
    Lưu ý: Apriori xét tập hành động cùng phiên (co-occurrence), không khẳng định thứ tự nhân quả.
    """

    antecedents: tuple[str, ...]
    consequent: str
    consequent_device_id: str
    consequent_intent: str
    support_count: int
    total_transactions: int
    support: float
    confidence: float
    lift: float

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["antecedents"] = list(self.antecedents)
        return data


class AssociationAnalyzer:
    """
    Khai phá luật kết hợp (Support, Confidence, Lift) bằng thuật toán Apriori
    trên danh sách transaction đã được chuẩn hóa từ DataProcessor.process().
    """

    def __init__(
        self,
        min_support: float = 0.1,
        min_confidence: float = 0.6,
        min_lift: float = 1.1,
        min_support_count: int = 3,
        max_itemset_size: int = 3,
        exclude_same_device: bool = True,
    ) -> None:
        if not (0.0 < min_support <= 1.0):
            raise ValueError("min_support phải nằm trong khoảng (0, 1].")
        if not (0.0 < min_confidence <= 1.0):
            raise ValueError("min_confidence phải nằm trong khoảng (0, 1].")
        if min_lift <= 0.0:
            raise ValueError("min_lift phải lớn hơn 0.")
        if min_support_count <= 0:
            raise ValueError("min_support_count phải lớn hơn 0.")
        if max_itemset_size < 2:
            raise ValueError("max_itemset_size phải >= 2.")

        self.min_support = min_support
        self.min_confidence = min_confidence
        self.min_lift = min_lift
        self.min_support_count = min_support_count
        self.max_itemset_size = max_itemset_size
        self.exclude_same_device = exclude_same_device

    @staticmethod
    def _split_action_key(action_key: str) -> tuple[str, str]:
        """Tách device_id và intent từ dấu ':' cuối cùng để an toàn khi device_id chứa ':'."""
        if ":" in action_key:
            dev_id, intent = action_key.rsplit(":", 1)
            return dev_id, intent
        return action_key, ""

    def _validate_and_normalize_transactions(
        self,
        transactions: Iterable[Iterable[str]],
    ) -> list[frozenset[str]]:
        if isinstance(transactions, (str, bytes)) or not isinstance(
            transactions, Iterable
        ):
            raise TypeError(
                "Đầu vào 'transactions' phải là một danh sách các phiên (Iterable[Iterable[str]])."
            )

        normalized_sets: list[frozenset[str]] = []
        for idx, tx in enumerate(transactions):
            if isinstance(tx, (str, bytes)) or not isinstance(tx, Iterable):
                raise TypeError(
                    f"Transaction tại vị trí {idx} không hợp lệ (cần Iterable[str])."
                )

            cleaned_items: list[str] = []
            for item in tx:
                if not isinstance(item, str):
                    raise TypeError(
                        f"Phần tử trong transaction #{idx} phải là chuỗi str, nhận được {type(item).__name__}."
                    )
                stripped = item.strip()
                if stripped:
                    cleaned_items.append(stripped)

            if cleaned_items:
                normalized_sets.append(frozenset(cleaned_items))

        return normalized_sets

    def analyze(
        self,
        transactions: Iterable[Iterable[str]] | None,
    ) -> list[AssociationRule]:
        if transactions is None:
            return []

        tx_sets = self._validate_and_normalize_transactions(transactions)
        total_tx = len(tx_sets)
        if total_tx < self.min_support_count:
            return []

        min_count_threshold = max(
            self.min_support_count,
            int(self.min_support * total_tx + 1e-9),
        )

        # 1. Tìm 1-itemsets phổ biến
        item_counter: Counter[str] = Counter()
        for tx in tx_sets:
            item_counter.update(tx)

        frequent_itemsets: dict[frozenset[str], int] = {
            frozenset([item]): count
            for item, count in item_counter.items()
            if count >= min_count_threshold
        }

        if not frequent_itemsets:
            return []

        current_l = set(frequent_itemsets.keys())
        k = 2

        # 2. Mở rộng k-itemsets phổ biến theo thuật toán Apriori
        while current_l and k <= self.max_itemset_size:
            union_items = sorted(set().union(*current_l))
            candidates = [
                frozenset(comb) for comb in combinations(union_items, k)
            ]

            valid_candidates = [
                cand
                for cand in candidates
                if all(
                    frozenset(sub) in frequent_itemsets
                    for sub in combinations(cand, k - 1)
                )
            ]

            if not valid_candidates:
                break

            cand_counts: Counter[frozenset[str]] = Counter()
            for tx in tx_sets:
                for cand in valid_candidates:
                    if cand.issubset(tx):
                        cand_counts[cand] += 1

            next_l: set[frozenset[str]] = set()
            for cand, count in cand_counts.items():
                if count >= min_count_threshold:
                    frequent_itemsets[cand] = count
                    next_l.add(cand)

            current_l = next_l
            k += 1

        # 3. Sinh luật kết hợp antecedents -> consequent và tính Support, Confidence, Lift
        rules: list[AssociationRule] = []
        for itemset, pair_count in frequent_itemsets.items():
            if len(itemset) < 2:
                continue

            support = pair_count / total_tx
            if support < self.min_support:
                continue

            for consequent in sorted(itemset):
                antecedent_set = itemset - {consequent}
                antecedent_count = frequent_itemsets.get(antecedent_set, 0)
                consequent_count = frequent_itemsets.get(frozenset([consequent]), 0)

                if antecedent_count == 0 or consequent_count == 0:
                    continue

                cons_dev, cons_intent = self._split_action_key(consequent)
                if self.exclude_same_device:
                    ant_devices = {
                        self._split_action_key(a)[0] for a in antecedent_set
                    }
                    if cons_dev in ant_devices:
                        continue

                confidence = pair_count / antecedent_count
                consequent_support = consequent_count / total_tx
                lift = confidence / consequent_support

                if confidence >= self.min_confidence and lift >= self.min_lift:
                    rules.append(
                        AssociationRule(
                            antecedents=tuple(sorted(antecedent_set)),
                            consequent=consequent,
                            consequent_device_id=cons_dev,
                            consequent_intent=cons_intent,
                            support_count=pair_count,
                            total_transactions=total_tx,
                            support=round(support, 4),
                            confidence=round(confidence, 4),
                            lift=round(lift, 4),
                        )
                    )

        rules.sort(
            key=lambda r: (r.confidence, r.lift, r.support),
            reverse=True,
        )
        return rules


if __name__ == "__main__":
    from pathlib import Path
    from src.recommender.data_processor import DataProcessor

    sample_csv = (
        Path(__file__).resolve().parents[2]
        / "data"
        / "recommender_samples"
        / "command_history.csv"
    )
    dp = DataProcessor()
    _, txs, _ = dp.process(dp.load_csv(sample_csv))

    analyzer = AssociationAnalyzer()
    rules = analyzer.analyze(txs)

    print(
        f"=== KẾT QUẢ PHÂN TÍCH LUẬT KẾT HỢP ({len(rules)} luật trên {len(txs)} transactions) ==="
    )
    for r in rules:
        print(
            f"- {list(r.antecedents)} -> {r.consequent:<24} | "
            f"supp={r.support:.4f} ({r.support_count}/{r.total_transactions}) | "
            f"conf={r.confidence:.4f} | lift={r.lift:.4f}"
        )