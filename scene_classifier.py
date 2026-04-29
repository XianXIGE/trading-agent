"""
场景分类器 — 精细化市场状态识别
为经验检索提供精准的标签，让 Agent 能区分不同场景
"""
import json, time, os, sys
from typing import Optional, Dict, List

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from market_data import collect_market_snapshot, get_klines


class SceneClassifier:
    """
    多维度市场场景分类器
    输出结构化的场景标签，用于经验检索匹配 + 决策上下文
    """
    
    @staticmethod
    def classify(snapshot: dict) -> dict:
        """
        对市场快照进行多维度分类
        返回结构化的场景对象
        """
        regime = SceneClassifier._regime(snapshot)
        volatility = SceneClassifier._volatility(snapshot)
        volume = SceneClassifier._volume_env(snapshot)
        crowding = SceneClassifier._crowding(snapshot)
        momentum = SceneClassifier._momentum(snapshot)
        macro = SceneClassifier._macro_window()
        
        # 综合场景标签（用于经验检索）
        scene_tags = SceneClassifier._build_tags(
            regime, volatility, volume, crowding, momentum, macro
        )
        
        return {
            "regime": regime,           # 趋势状态
            "volatility": volatility,   # 波动率
            "volume_env": volume,       # 成交量环境
            "crowding": crowding,       # 多空拥挤度
            "momentum": momentum,       # 动量状态
            "macro_window": macro,      # 宏观窗口
            "scene_tags": scene_tags,   # 检索用标签
            "rsi_zone": SceneClassifier._rsi_zone(snapshot),
            "summary": " | ".join(scene_tags[:5]),
        }
    
    @staticmethod
    def _regime(snapshot: dict) -> str:
        """趋势状态分类"""
        adx = snapshot.get("adx", 25)
        change_24h = abs(snapshot.get("change_24h", 0))
        
        if adx >= 40:
            return "strong_trend"
        elif adx >= 25:
            if change_24h > 5:
                return "trending"
            return "weak_trend"
        else:
            return "ranging"
    
    @staticmethod
    def _volatility(snapshot: dict) -> str:
        """波动率分类"""
        change_24h = abs(snapshot.get("change_24h", 0))
        volume_ratio = snapshot.get("volume_ratio", 1)
        
        if change_24h > 8 and volume_ratio > 1.8:
            return "high_vol"
        elif change_24h > 4 or volume_ratio > 1.5:
            return "normal_vol"
        else:
            return "low_vol"
    
    @staticmethod
    def _volume_env(snapshot: dict) -> str:
        """成交量环境分类"""
        ratio = snapshot.get("volume_ratio", 1)
        if ratio > 2:
            return "heavy_volume"
        elif ratio > 1.3:
            return "expanding_volume"
        elif ratio < 0.6:
            return "shrinking_volume"
        else:
            return "normal_volume"
    
    @staticmethod
    def _crowding(snapshot: dict) -> str:
        """多空拥挤度分类"""
        lsr = snapshot.get("long_short_ratio")
        if lsr is None:
            return "unknown"
        if lsr >= 2.0:
            return "crowded_long"
        elif lsr >= 1.5:
            return "slight_long"
        elif lsr <= 0.6:
            return "crowded_short"
        elif lsr <= 0.8:
            return "slight_short"
        else:
            return "balanced"
    
    @staticmethod
    def _momentum(snapshot: dict) -> str:
        """动量状态"""
        rsi = snapshot.get("rsi_1h", 50)
        change_15m = snapshot.get("change_15m", 0)
        change_1h = snapshot.get("change_1h", 0)
        
        if rsi > 75 and change_15m > 1:
            return "overbought_rising"
        elif rsi > 70:
            return "overbought"
        elif rsi < 25 and change_15m < -1:
            return "oversold_falling"
        elif rsi < 30:
            return "oversold"
        
        if abs(change_1h) < 0.5 and abs(change_15m) < 0.3:
            return "flat"
        
        if change_1h > 2:
            return "rising_fast"
        elif change_1h < -2:
            return "falling_fast"
        elif change_1h > 0:
            return "rising_slow"
        else:
            return "falling_slow"
    
    @staticmethod
    def _rsi_zone(snapshot: dict) -> str:
        """RSI区间"""
        rsi = snapshot.get("rsi_1h", 50)
        if rsi < 25:
            return "deep_oversold"
        elif rsi < 35:
            return "oversold"
        elif rsi < 45:
            return "lower_mid"
        elif rsi < 55:
            return "mid"
        elif rsi < 65:
            return "upper_mid"
        elif rsi < 75:
            return "overbought"
        else:
            return "deep_overbought"
    
    @staticmethod
    def _macro_window() -> str:
        """检测当前宏观事件窗口"""
        now = time.localtime()
        month = now.tm_mon
        day = now.tm_mday
        hour = now.tm_hour
        
        # FOMC 通常在每月的某个周三（简化版）
        # 实际应该从日历API获取
        fomc_dates = [  # 2026年FOMC会议日期（预设）
            (1, 28), (3, 18), (5, 6), (6, 17),
            (7, 29), (9, 16), (11, 5), (12, 16)
        ]
        
        for m, d in fomc_dates:
            if m == month:
                diff = abs(day - d)
                if diff <= 1:
                    return "fomc_day"
                elif diff <= 3:
                    return "pre_fomc" if day < d else "post_fomc"
        
        # 非农通常在每月第一个周五
        if day <= 7 and now.tm_wday == 4:
            return "nfp_day"
        
        # 周末
        if now.tm_wday >= 5:
            return "weekend"
        
        return "normal"
    
    @staticmethod
    def _build_tags(regime: str, volatility: str, volume: str,
                    crowding: str, momentum: str, macro: str) -> list:
        """构建检索用标签列表"""
        tags = [regime]
        if volatility != "normal_vol":
            tags.append(volatility)
        if volume != "normal_volume":
            tags.append(volume)
        if crowding != "balanced" and crowding != "unknown":
            tags.append(crowding)
        tags.append(momentum)
        if macro != "normal":
            tags.append(macro)
        return tags


def enrich_snapshot_with_scene(snapshot: dict) -> dict:
    """给市场快照附加场景分类信息"""
    scene = SceneClassifier.classify(snapshot)
    snapshot["scene"] = scene
    snapshot["scene_tags"] = scene["scene_tags"]
    return snapshot


if __name__ == "__main__":
    snap = collect_market_snapshot("ETHUSDT")
    scene = SceneClassifier.classify(snap)
    print(json.dumps(scene, indent=2, ensure_ascii=False))
