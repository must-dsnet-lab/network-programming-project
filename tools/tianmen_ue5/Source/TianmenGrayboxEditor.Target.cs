using UnrealBuildTool;

public class TianmenGrayboxEditorTarget : TargetRules
{
    public TianmenGrayboxEditorTarget(TargetInfo Target) : base(Target)
    {
        Type = TargetType.Editor;
        DefaultBuildSettings = BuildSettingsVersion.Latest;
        IncludeOrderVersion = EngineIncludeOrderVersion.Latest;
        ExtraModuleNames.Add("TianmenGraybox");
    }
}
