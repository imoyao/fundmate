export type SearchTab = "asset" | "menu";

/** 菜单搜索历史条目（产品资源历史见 productSearchModel.ts 的 AssetHistoryEntry） */
interface optionsItem {
  path: string;
  type: "history";
  meta: {
    icon?: string;
    title?: string;
  };
}

/** 菜单结果 / 菜单历史列表项 */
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

export type { optionsItem, SearchResultOption, ResultProps };
