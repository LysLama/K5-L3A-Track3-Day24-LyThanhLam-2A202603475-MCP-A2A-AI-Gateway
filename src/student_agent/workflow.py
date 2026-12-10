from __future__ import annotations

from collections import defaultdict
from typing import Any

from . import OUTPUT_SCHEMA_VERSION
from .fallback import insufficient_evidence_output
from .trace import TraceWriter

# ponytail: Only import here; actual types will be available at runtime.
ResilientGateway = Any


async def solve_case(
    case: dict[str, Any], gateway: ResilientGateway, trace: TraceWriter
) -> dict[str, Any]:
    case_id = case["case_id"]
    customer_id = case.get("customer_id")
    referenced_order_ids = case.get("referenced_order_ids") or []
    # 1. Coordinator: missing order reference
    if not referenced_order_ids:
        trace.emit(
            case_id=case_id,
            event_type="policy_decided",
            actor="policy_agent",
            decision_code="MISSING_ORDER_REFERENCE",
        )
        trace.emit(case_id=case_id, event_type="handoff", actor="policy_agent", target="verifier")
        trace.emit(case_id=case_id, event_type="verification_completed", actor="verifier")
        return {
            "schema_version": OUTPUT_SCHEMA_VERSION,
            "case_id": case_id,
            "assessment": {
                "primary_issue": "insufficient_evidence",
                "case_status": "needs_investigation",
                "confidence": 0.85,
            },
            "affected_entities": {
                "order_ids": [],
                "item_ids": [],
                "seller_ids": [],
                "payment_references": [],
                "shipment_ids": [],
            },
            "root_cause_analysis": {
                "ranked_causes": [{"cause_code": "MISSING_ORDER_REFERENCE", "rank": 1}],
                "responsible_parties": [{"party_type": "unknown", "party_id": None}],
            },
            "evidence_refs": [],
            "data_conflicts": [],
            "financial_resolution": {
                "currency": "BRL",
                "recommended_refund_brl": 0.0,
                "refund_lines": [],
            },
            "resolution_actions": ["REQUEST_VALID_ORDER_ID", "ESCALATE_FOR_INVESTIGATION"],
        }

    order_id = referenced_order_ids[0]
    trace.emit(
        case_id=case_id, event_type="task_assigned", actor="coordinator", target="order_agent"
    )
    trace.emit(case_id=case_id, event_type="handoff", actor="coordinator", target="order_agent")
    # 2. order_agent
    order_env = await gateway.call("get_order", case_id=case_id, order_id=order_id)
    order_ref = order_env["evidence_ref"]
    order_data = order_env["data"]
    trace.emit(
        case_id=case_id,
        event_type="tool_result_consumed",
        actor="order_agent",
        tool_name="get_order",
        evidence_refs=[order_ref],
    )
    if order_data.get("found") is False:
        trace.emit(
            case_id=case_id, event_type="handoff", actor="order_agent", target="policy_agent"
        )
        trace.emit(
            case_id=case_id,
            event_type="policy_decided",
            actor="policy_agent",
            decision_code="ORDER_NOT_FOUND",
            evidence_refs=[order_ref],
        )
        trace.emit(case_id=case_id, event_type="handoff", actor="policy_agent", target="verifier")
        trace.emit(
            case_id=case_id,
            event_type="verification_completed",
            actor="verifier",
            evidence_refs=[order_ref],
        )
        return {
            "schema_version": OUTPUT_SCHEMA_VERSION,
            "case_id": case_id,
            "assessment": {
                "primary_issue": "insufficient_evidence",
                "case_status": "needs_investigation",
                "confidence": 0.85,
            },
            "affected_entities": {
                "order_ids": [],
                "item_ids": [],
                "seller_ids": [],
                "payment_references": [],
                "shipment_ids": [],
            },
            "claim_assessments": [
                {
                    "claim_id": "CLAIM_1",
                    "verdict": "insufficient_evidence",
                    "confidence": 0.85,
                    "evidence_refs": [order_ref],
                }
            ],
            "root_cause_analysis": {
                "ranked_causes": [{"cause_code": "ORDER_NOT_FOUND", "rank": 1}],
                "responsible_parties": [{"party_type": "unknown", "party_id": None}],
            },
            "evidence_refs": [order_ref],
            "data_conflicts": [],
            "financial_resolution": {
                "currency": "BRL",
                "recommended_refund_brl": 0.0,
                "refund_lines": [],
            },
            "resolution_actions": ["REQUEST_VALID_ORDER_ID", "ESCALATE_FOR_INVESTIGATION"],
        }

    items_env = await gateway.call("get_order_items", case_id=case_id, order_id=order_id)
    items_ref = items_env["evidence_ref"]
    items = items_env["data"].get("items", [])
    trace.emit(
        case_id=case_id,
        event_type="tool_result_consumed",
        actor="order_agent",
        tool_name="get_order_items",
        evidence_refs=[items_ref],
    )

    # 3. payment_agent
    trace.emit(
        case_id=case_id, event_type="task_assigned", actor="coordinator", target="payment_agent"
    )
    trace.emit(case_id=case_id, event_type="handoff", actor="coordinator", target="payment_agent")
    pay_env = await gateway.call("get_payments", case_id=case_id, order_id=order_id)
    pay_ref = pay_env["evidence_ref"]
    payments = pay_env["data"].get("payments", [])
    trace.emit(
        case_id=case_id,
        event_type="tool_result_consumed",
        actor="payment_agent",
        tool_name="get_payments",
        evidence_refs=[pay_ref],
    )

    # 4. refund_agent
    trace.emit(
        case_id=case_id, event_type="task_assigned", actor="coordinator", target="refund_agent"
    )
    trace.emit(case_id=case_id, event_type="handoff", actor="coordinator", target="refund_agent")
    ref_env = await gateway.call("get_refunds", case_id=case_id, order_id=order_id)
    ref_ref = ref_env["evidence_ref"]
    refunds = ref_env["data"].get("refunds", [])
    trace.emit(
        case_id=case_id,
        event_type="tool_result_consumed",
        actor="refund_agent",
        tool_name="get_refunds",
        evidence_refs=[ref_ref],
    )

    # 5. shipment_agent (only if delivered and not canceled/unavailable and no refunds)
    order_status = order_data.get("order_status")
    ship_env = None
    ship_ref = None
    ship_data = None
    shipment_ids = []
    data_conflicts = []
    if (
        order_status == "delivered"
        and order_status not in ("canceled", "unavailable")
        and not refunds
    ):
        trace.emit(
            case_id=case_id,
            event_type="task_assigned",
            actor="coordinator",
            target="shipment_agent",
        )
        trace.emit(
            case_id=case_id, event_type="handoff", actor="coordinator", target="shipment_agent"
        )
        ship_env = await gateway.call("get_shipment", case_id=case_id, order_id=order_id)
        ship_ref = ship_env["evidence_ref"]
        ship_data = ship_env["data"]
        trace.emit(
            case_id=case_id,
            event_type="tool_result_consumed",
            actor="shipment_agent",
            tool_name="get_shipment",
            evidence_refs=[ship_ref],
        )
        # Delivery date conflict?
        try:
            if (
                ship_data.get("found") is not False
                and order_data.get("order_delivered_customer_date")
                and ship_data.get("delivered_at")
                and isinstance(order_data.get("order_delivered_customer_date"), str)
                and isinstance(ship_data.get("delivered_at"), str)
            ):
                od = order_data["order_delivered_customer_date"][:10]
                sd = ship_data["delivered_at"][:10]
                if od != sd:
                    data_conflicts.append(
                        {
                            "field": "delivered_at",
                            "sources": ["order", "shipment"],
                            "selected_source": "shipment",
                            "resolution_code": "PREFER_CARRIER_TRACKING",
                        }
                    )
        except Exception:
            pass
    if ship_data and ship_data.get("found") is not False and ship_data.get("shipment_id"):
        shipment_ids = [str(ship_data["shipment_id"])]
    # -- Affected entities
    order_ids = [order_id] if order_id else []
    item_ids = [str(itm["item_id"]) for itm in items if itm.get("item_id")] if items else []
    seller_ids = list({str(itm.get("seller_id")) for itm in items if itm.get("seller_id")})[:20]
    payment_references = (
        [str(p.get("payment_reference")) for p in payments if p.get("payment_reference")]
        if payments
        else []
    )
    # 6. policy_agent (handoff)
    trace.emit(case_id=case_id, event_type="handoff", actor="coordinator", target="policy_agent")
    evidence_refs = [order_ref, items_ref, pay_ref, ref_ref]
    if ship_ref:
        evidence_refs.append(ship_ref)
    # Deduplicate
    evidence_refs = list(dict.fromkeys([ref for ref in evidence_refs if ref]))[:30]
    # If data_conflicts present, fetch get_policy(topic="data_sources")
    if data_conflicts:
        p_env = await gateway.call("get_policy", case_id=case_id, topic="data_sources")
        p_ref = p_env["evidence_ref"]
        evidence_refs.append(p_ref)
        trace.emit(
            case_id=case_id,
            event_type="tool_result_consumed",
            actor="policy_agent",
            tool_name="get_policy",
            evidence_refs=[p_ref],
        )
    primary_issue = None
    case_status = None
    confidence = None
    verdict = None
    cause_code = None
    responsible_parties = []
    ranked_causes = []
    refund_lines = []
    recommended_refund_brl = 0.0
    resolution_actions = []
    claim_assessments = []
    used_policy_refs = []
    # Refunds branch
    if refunds:
        # get_policy(topic="refund_sla")
        p_env = await gateway.call("get_policy", case_id=case_id, topic="refund_sla")
        p_ref = p_env["evidence_ref"]
        used_policy_refs.append(p_ref)
        trace.emit(
            case_id=case_id,
            event_type="tool_result_consumed",
            actor="policy_agent",
            tool_name="get_policy",
            evidence_refs=[p_ref],
        )
        failed = [r for r in refunds if r.get("status") == "failed"]
        [r for r in refunds if r.get("status") == "pending"]
        if failed:
            primary_issue = "refund_failed"
            case_status = "action_required"
            confidence = 0.95
            verdict = "supported"
            cause_code = "PAYMENT_PROVIDER_REFUND_FAILED"
            responsible_parties = [{"party_type": "payment_provider", "party_id": None}]
            refund_lines = [
                {
                    "reason_code": "FAILED_REFUND_REISSUE",
                    "amount_brl": round(float(r.get("amount", 0)), 2),
                    "entity_id": r.get("refund_id") or order_id,
                }
                for r in failed
            ]
            resolution_actions = ["REISSUE_FAILED_REFUND", "NOTIFY_CUSTOMER"]
        else:
            primary_issue = "refund_pending"
            case_status = "no_action"
            confidence = 0.95
            verdict = "partially_supported"
            cause_code = "REFUND_PENDING_WITHIN_SLA"
            responsible_parties = [{"party_type": "payment_provider", "party_id": None}]
            refund_lines = []
            resolution_actions = ["INFORM_CUSTOMER_REFUND_ETA"]
    # Canceled order
    elif order_status == "canceled":
        p_env = await gateway.call("get_policy", case_id=case_id, topic="refund")
        p_ref = p_env["evidence_ref"]
        used_policy_refs.append(p_ref)
        trace.emit(
            case_id=case_id,
            event_type="tool_result_consumed",
            actor="policy_agent",
            tool_name="get_policy",
            evidence_refs=[p_ref],
        )
        captured = [p for p in payments if p.get("status") == "captured"]
        total_paid = round(sum(float(p.get("payment_value", 0) or 0) for p in captured), 2)
        primary_issue = "canceled_order_paid"
        case_status = "action_required"
        confidence = 0.95
        verdict = "supported"
        cause_code = "CANCELED_ORDER_CAPTURED_PAYMENT"
        responsible_parties = [{"party_type": "platform", "party_id": None}]
        refund_lines = (
            [
                {
                    "reason_code": "CANCELED_ORDER_REFUND",
                    "amount_brl": total_paid,
                    "entity_id": order_id,
                }
            ]
            if total_paid > 0
            else []
        )
        resolution_actions = ["ISSUE_FULL_REFUND", "NOTIFY_CUSTOMER"]
    # Unavailable order
    elif order_status == "unavailable":
        p_env = await gateway.call("get_policy", case_id=case_id, topic="refund")
        p_ref = p_env["evidence_ref"]
        used_policy_refs.append(p_ref)
        trace.emit(
            case_id=case_id,
            event_type="tool_result_consumed",
            actor="policy_agent",
            tool_name="get_policy",
            evidence_refs=[p_ref],
        )
        captured = [p for p in payments if p.get("status") == "captured"]
        total_paid = round(sum(float(p.get("payment_value", 0) or 0) for p in captured), 2)
        primary_issue = "unavailable_order_paid"
        case_status = "action_required"
        confidence = 0.95
        verdict = "supported"
        cause_code = "UNAVAILABLE_ORDER_CAPTURED_PAYMENT"
        responsible_parties = [{"party_type": "platform", "party_id": None}]
        refund_lines = (
            [
                {
                    "reason_code": "UNAVAILABLE_ORDER_REFUND",
                    "amount_brl": total_paid,
                    "entity_id": order_id,
                }
            ]
            if total_paid > 0
            else []
        )
        resolution_actions = ["ISSUE_FULL_REFUND", "NOTIFY_CUSTOMER"]
    # Delivered: split/mismatch/duplicate payments, late delivery, or unsupported claim
    elif order_status == "delivered":
        captured = [p for p in payments if p.get("status") == "captured"]
        total_paid = round(sum(float(p.get("payment_value", 0) or 0) for p in captured), 2)
        expected_total = round(
            sum(
                float(i.get("price", 0) or 0) + float(i.get("freight_value", 0) or 0) for i in items
            ),
            2,
        )
        diff = round(total_paid - expected_total, 2)
        # group captured by (authorization_id, amount)
        groupmap = defaultdict(list)
        for p in captured:
            k = (p.get("authorization_id"), round(float(p.get("payment_value", 0) or 0), 2))
            groupmap[k].append(p)
        dup_groups = [grp for grp in groupmap.values() if len(grp) > 1]
        if dup_groups:
            p_env = await gateway.call("get_policy", case_id=case_id, topic="payments")
            p_ref = p_env["evidence_ref"]
            used_policy_refs.append(p_ref)
            trace.emit(
                case_id=case_id,
                event_type="tool_result_consumed",
                actor="policy_agent",
                tool_name="get_policy",
                evidence_refs=[p_ref],
            )
            primary_issue = "duplicate_charge"
            case_status = "action_required"
            confidence = 0.95
            verdict = "supported"
            cause_code = "DUPLICATE_PAYMENT_CAPTURE"
            responsible_parties = [{"party_type": "payment_provider", "party_id": None}]
            refund_lines = [
                {
                    "reason_code": "DUPLICATE_CAPTURE_REFUND",
                    "amount_brl": round(float(p.get("payment_value", 0) or 0), 2),
                    "entity_id": p.get("payment_reference") or order_id,
                }
                for grp in dup_groups
                for p in grp[1:]
            ]
            resolution_actions = ["REFUND_DUPLICATE_CAPTURE", "NOTIFY_CUSTOMER"]
        elif abs(diff) > 0.02:
            p_env = await gateway.call("get_policy", case_id=case_id, topic="payments")
            p_ref = p_env["evidence_ref"]
            used_policy_refs.append(p_ref)
            trace.emit(
                case_id=case_id,
                event_type="tool_result_consumed",
                actor="policy_agent",
                tool_name="get_policy",
                evidence_refs=[p_ref],
            )
            primary_issue = "payment_mismatch"
            case_status = "action_required"
            confidence = 0.95
            verdict = "supported"
            cause_code = "PAYMENT_OVERCHARGE" if diff > 0 else "PAYMENT_UNDERCHARGE"
            responsible_parties = [{"party_type": "payment_provider", "party_id": None}]
            refund_lines = (
                [
                    {
                        "reason_code": "OVERCHARGE_REFUND",
                        "amount_brl": diff,
                        "entity_id": order_id,
                    }
                ]
                if diff > 0
                else []
            )
            resolution_actions = (
                ["ISSUE_OVERCHARGE_REFUND", "NOTIFY_CUSTOMER"]
                if diff > 0
                else ["RECONCILE_PAYMENT_MISMATCH", "NOTIFY_CUSTOMER"]
            )
        else:
            # late delivery
            if ship_data and ship_data.get("found") is not False:
                delivered_at = ship_data.get("delivered_at")
                estimated_at = order_data.get("order_estimated_delivery_date") or ship_data.get(
                    "estimated_delivery_date"
                )
            else:
                delivered_at = order_data.get("order_delivered_customer_date")
                estimated_at = order_data.get("order_estimated_delivery_date")
            is_late = bool(
                delivered_at
                and estimated_at
                and isinstance(delivered_at, str)
                and isinstance(estimated_at, str)
                and delivered_at[:10] > estimated_at[:10]
            )
            if is_late:
                p_env = await gateway.call("get_policy", case_id=case_id, topic="late_delivery")
                p_ref = p_env["evidence_ref"]
                used_policy_refs.append(p_ref)
                trace.emit(
                    case_id=case_id,
                    event_type="tool_result_consumed",
                    actor="policy_agent",
                    tool_name="get_policy",
                    evidence_refs=[p_ref],
                )
                handed = (
                    ship_data.get("handed_to_carrier_at")
                    if ship_data and ship_data.get("found") is not False
                    else None
                ) or order_data.get("order_delivered_carrier_date")
                latest_limit = None
                for i in items:
                    if i.get("shipping_limit_date"):
                        val = i["shipping_limit_date"]
                        latest_limit = (
                            max(latest_limit, val) if latest_limit and val > latest_limit else val
                        )
                freight_total = round(sum(float(i.get("freight_value", 0) or 0) for i in items), 2)
                refund_lines = (
                    [
                        {
                            "reason_code": "LATE_DELIVERY_FREIGHT_REFUND",
                            "amount_brl": freight_total,
                            "entity_id": order_id,
                        }
                    ]
                    if freight_total > 0
                    else []
                )
                conf = 0.90 if data_conflicts else 0.95
                seller_ids_short = seller_ids[:5] if seller_ids else []
                if handed and latest_limit and handed > latest_limit:
                    primary_issue = "late_delivery_seller"
                    case_status = "action_required"
                    confidence = conf
                    verdict = "supported"
                    cause_code = "SELLER_LATE_HANDOFF"
                    responsible_parties = (
                        [{"party_type": "seller", "party_id": sid} for sid in seller_ids_short]
                        if seller_ids_short
                        else [{"party_type": "seller", "party_id": None}]
                    )
                    resolution_actions = [
                        "ISSUE_FREIGHT_REFUND",
                        "LOG_SELLER_SLA_BREACH",
                        "NOTIFY_CUSTOMER",
                    ]
                else:
                    carrier_id = (
                        ship_data.get("carrier_id")
                        if ship_data and ship_data.get("found") is not False
                        else None
                    )
                    primary_issue = "late_delivery_logistics"
                    case_status = "action_required"
                    confidence = conf
                    verdict = "supported"
                    cause_code = "CARRIER_TRANSIT_DELAY"
                    responsible_parties = [
                        {"party_type": "logistics_provider", "party_id": carrier_id}
                    ]
                    resolution_actions = [
                        "ISSUE_FREIGHT_REFUND",
                        "LOG_CARRIER_DELAY",
                        "NOTIFY_CUSTOMER",
                    ]
            elif len(captured) > 1:
                p_env = await gateway.call("get_policy", case_id=case_id, topic="payments")
                p_ref = p_env["evidence_ref"]
                used_policy_refs.append(p_ref)
                trace.emit(
                    case_id=case_id,
                    event_type="tool_result_consumed",
                    actor="policy_agent",
                    tool_name="get_policy",
                    evidence_refs=[p_ref],
                )
                primary_issue = "valid_split_payment"
                case_status = "no_action"
                confidence = 0.95
                verdict = "unsupported"
                cause_code = "VALID_SPLIT_PAYMENT"
                responsible_parties = [{"party_type": "customer", "party_id": customer_id}]
                refund_lines = []
                resolution_actions = ["EXPLAIN_SPLIT_PAYMENT_TO_CUSTOMER"]
            else:
                p_env = await gateway.call("get_policy", case_id=case_id, topic="late_delivery")
                p_ref = p_env["evidence_ref"]
                used_policy_refs.append(p_ref)
                trace.emit(
                    case_id=case_id,
                    event_type="tool_result_consumed",
                    actor="policy_agent",
                    tool_name="get_policy",
                    evidence_refs=[p_ref],
                )
                primary_issue = "unsupported_claim"
                case_status = "no_action"
                confidence = 0.95
                verdict = "unsupported"
                cause_code = "CLAIM_CONTRADICTED_BY_EVIDENCE"
                responsible_parties = [{"party_type": "customer", "party_id": customer_id}]
                refund_lines = []
                resolution_actions = ["REJECT_CLAIM_WITH_DELIVERY_PROOF"]
    else:
        # Fallback if no clear outcome
        return insufficient_evidence_output(
            case_id, reason="insufficient_evidence", evidence_refs=evidence_refs
        )

    # Finalize: claim_assessments, root_cause_analysis, deduplication
    if primary_issue is None:
        return insufficient_evidence_output(
            case_id, reason="insufficient_evidence", evidence_refs=evidence_refs
        )
    # -- root_cause_analysis
    ranked_causes = [{"cause_code": cause_code, "rank": 1}] if cause_code else []
    # evidence_refs: max 30
    all_evidence_refs = list(dict.fromkeys([*evidence_refs, *used_policy_refs]))[:30]
    # resolution_actions: max 8, deduplicate
    resolution_actions = list(dict.fromkeys(resolution_actions))[:8]
    refund_lines = [dict(line) for line in refund_lines][:10]
    # affected_entities: all capped at 20, dedup
    item_ids = list(dict.fromkeys(item_ids))[:20]
    seller_ids = list(dict.fromkeys(seller_ids))[:20]
    payment_references = list(dict.fromkeys(payment_references))[:20]
    shipment_ids = list(dict.fromkeys(shipment_ids))[:20]
    # data_conflicts: capped 5
    data_conflicts = data_conflicts[:5]
    # recommended refund (verifier postcondition)
    if case_status == "no_action":
        recommended_refund_brl = 0.0
        refund_lines = []
    else:
        recommended_refund_brl = round(sum(line["amount_brl"] for line in refund_lines), 2)
    # claim_assessments
    claim_assessments = [
        {
            "claim_id": "CLAIM_1",
            "verdict": verdict if verdict else "insufficient_evidence",
            "confidence": confidence,
            "evidence_refs": all_evidence_refs,
        }
    ]
    # -- verifier (handoff)
    trace.emit(
        case_id=case_id,
        event_type="policy_decided",
        actor="policy_agent",
        decision_code=cause_code,
        evidence_refs=all_evidence_refs,
    )
    trace.emit(case_id=case_id, event_type="handoff", actor="policy_agent", target="verifier")
    trace.emit(
        case_id=case_id,
        event_type="verification_completed",
        actor="verifier",
        evidence_refs=all_evidence_refs,
    )
    return {
        "schema_version": OUTPUT_SCHEMA_VERSION,
        "case_id": case_id,
        "assessment": {
            "primary_issue": primary_issue,
            "case_status": case_status,
            "confidence": confidence,
        },
        "affected_entities": {
            "order_ids": order_ids,
            "item_ids": item_ids,
            "seller_ids": seller_ids,
            "payment_references": payment_references,
            "shipment_ids": shipment_ids,
        },
        "claim_assessments": claim_assessments,
        "root_cause_analysis": {
            "ranked_causes": ranked_causes,
            "responsible_parties": responsible_parties,
        },
        "evidence_refs": all_evidence_refs,
        "data_conflicts": data_conflicts,
        "financial_resolution": {
            "currency": "BRL",
            "recommended_refund_brl": recommended_refund_brl,
            "refund_lines": refund_lines,
        },
        "resolution_actions": resolution_actions,
    }


# → skipped: full typed dataclasses/validations, add when tighter compile-time enforcement needed.
# → skipped: full enum/string constant factoring, add when >10 usages or risk of typo grows.
# → skipped: shipment_ids multivalues (only ever 1 in this v1 pipeline).
