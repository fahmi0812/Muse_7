"""Configuration resolver and robust subset YAML parser for Muse 7."""
import os
from pathlib import Path
from typing import Any, Dict, List

def _strip_inline_comment(line: str) -> str:
    in_single = False
    in_double = False
    escaped = False
    for idx, char in enumerate(line):
        if escaped:
            escaped = False
            continue
        if char == '\\':
            escaped = True
            continue
        if char == "'" and not in_double:
            in_single = not in_single
        elif char == '"' and not in_single:
            in_double = not in_double
        elif char == '#' and not in_single and not in_double:
            return line[:idx].rstrip()
    return line

def parse_simple_yaml(text: str) -> Dict[str, Any]:
    """Robust subset YAML parser supporting nested dicts, lists, bools, ints, floats, and strings."""
    result: Dict[str, Any] = {}
    lines = text.splitlines()
    i = 0
    n = len(lines)

    def parse_block(indent_level: int) -> Dict[str, Any]:
        nonlocal i
        block_dict: Dict[str, Any] = {}
        while i < n:
            raw_line = lines[i]
            if not raw_line.strip() or raw_line.lstrip().startswith("#"):
                i += 1
                continue

            cleaned_line = _strip_inline_comment(raw_line)
            if not cleaned_line.strip():
                i += 1
                continue

            stripped = cleaned_line.lstrip()
            indent = len(raw_line) - len(raw_line.lstrip())

            if indent < indent_level:
                break

            if ":" not in stripped:
                i += 1
                continue

            key, _, val_str = stripped.partition(":")
            key = key.strip()
            val_str = val_str.strip()
            i += 1

            if not val_str:
                # Check if next non-empty line is a list item or nested dict
                while i < n and (not lines[i].strip() or lines[i].lstrip().startswith("#")):
                    i += 1
                
                if i < n:
                    next_stripped = lines[i].lstrip()
                    next_indent = len(lines[i]) - len(next_stripped)
                    if next_indent > indent and next_stripped.startswith("- "):
                        # parse list block
                        lst: List[Any] = []
                        while i < n:
                            curr_line = lines[i]
                            if not curr_line.strip() or curr_line.lstrip().startswith("#"):
                                i += 1
                                continue
                            curr_stripped = curr_line.lstrip()
                            curr_indent = len(curr_line) - len(curr_stripped)
                            if curr_indent <= indent:
                                break
                            if curr_stripped.startswith("- "):
                                item_val = _strip_inline_comment(curr_stripped[2:]).strip()
                                lst.append(_parse_scalar(item_val))
                                i += 1
                            else:
                                break
                        block_dict[key] = lst
                    else:
                        # parse nested dict
                        block_dict[key] = parse_block(indent + 1)
                else:
                    block_dict[key] = {}
            elif val_str.startswith("[") and val_str.endswith("]"):
                items = [item.strip().strip('"\'') for item in val_str[1:-1].split(",") if item.strip()]
                block_dict[key] = items
            else:
                block_dict[key] = _parse_scalar(val_str)
        return block_dict

    return parse_block(0)

def _parse_scalar(s: str) -> Any:
    s_low = s.lower()
    if s_low == "true":
        return True
    if s_low == "false":
        return False
    if s_low in ("null", "none", "~"):
        return None
    try:
        if "." in s:
            return float(s)
        return int(s)
    except ValueError:
        return s.strip('"\'')

class Muse7Config:
    def __init__(self, home_override: Path | None = None):
        self.home = home_override or Path(os.environ.get("MUSE7_HOME", Path(__file__).resolve().parent.parent))
        self.data_dir = Path(os.environ.get("MUSE7_DATA_DIR", Path.home() / ".muse7"))
        self.skills_dir = Path(os.environ.get("MUSE7_SKILLS_DIR", self.home / "custom-skills"))
        self.user_skills_dir = Path(os.environ.get("MUSE7_USER_SKILLS_DIR", self.data_dir / "skills"))
        self.catalog_path = self.home / "registry" / "skill_catalog.json"
        self.connectors_dir = Path(os.environ.get("MUSE7_CONNECTORS_DIR", self.home / "connectors"))
        self.db_path = self.data_dir / "muse7.db"
        self.synonyms_path = self.home / "registry" / "synonyms_id_en.json"
        self.dead_ends_path = self.data_dir / "dead_ends.jsonl"
        
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "tmp").mkdir(parents=True, exist_ok=True)

        autonomy_path = self.home / "autonomy.yaml"
        self.autonomy: Dict[str, Any] = {}
        if autonomy_path.exists():
            try:
                self.autonomy = parse_simple_yaml(autonomy_path.read_text(encoding="utf-8"))
            except Exception:
                pass

    def get_resource_limits(self) -> Dict[str, Any]:
        defaults = {
            "rss_budget_mib": 250,
            "self_rss_target_mib": 40,
            "mem_abort_mib": 150,
            "mem_throttle_mib": 300,
            "mem_serial_mib": 600,
            "balloon_caution_mib": 4096,
            "psi_some_abort": 40.0,
            "psi_some_throttle": 15.0,
            "psi_some_serial": 3.0,
            "swap_abort_pct": 85.0,
            "nice_level": 10,
            "worker_threads": 1,
            "max_parallel_workers": 3
        }
        res = self.autonomy.get("resources", {})
        defaults.update(res)
        return defaults

def load_config(home_override: Path | None = None) -> Muse7Config:
    return Muse7Config(home_override)
