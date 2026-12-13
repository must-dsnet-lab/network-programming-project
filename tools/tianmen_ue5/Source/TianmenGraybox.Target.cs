using UnrealBuildTool;

public class TianmenGrayboxTarget : TargetRules
{
    public TianmenGrayboxTarget(TargetInfo Target) : base(Target)
    {
        Type = TargetType.Game;
        DefaultBuildSettings = BuildSettingsVersion.V7;
        IncludeOrderVersion = EngineIncludeOrderVersion.Unreal5_8;
        ExtraModuleNames.Add("TianmenGraybox");
    }
}
