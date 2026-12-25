interface optionsItem {
  path: string;
  type: "history" | "collect";
  meta: {
    icon?: string;
    title?: string;
  };
}

interface dragItem {
  oldIndex: number;
  newIndex: number;
}

/** 结果列表项（菜单结果无 history/collect 的 type 字段） */
interface SearchResultOption {
  path: string;
  meta?: {
    icon?: string;
    title?: string;
  };
}

interface ResultProps {
  value: string;
  options: Array<SearchResultOption>;
}

interface HistoryProps {
  value: string;
  options: Array<optionsItem>;
}

export type {
  optionsItem,
  dragItem,
  SearchResultOption,
  ResultProps,
  HistoryProps
};
