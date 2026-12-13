using UnrealBuildTool;

public class TianmenGrayboxEditorTarget : TargetRules
{
    public TianmenGrayboxEditorTarget(TargetInfo Target) : base(Target)
    {
        Type = TargetType.Editor;
        DefaultBuildSettings = BuildSettingsVersion.V7;
        IncludeOrderVersion = EngineIncludeOrderVersion.Unreal5_8;
        ExtraModuleNames.Add("TianmenGraybox");
    }
}
