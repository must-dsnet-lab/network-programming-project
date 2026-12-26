using UnrealBuildTool;

public class TianmenGraybox : ModuleRules
{
    public TianmenGraybox(ReadOnlyTargetRules Target) : base(Target)
    {
        PCHUsage = PCHUsageMode.UseExplicitOrSharedPCHs;
        PublicDependencyModuleNames.AddRange(new[] { "Core", "CoreUObject", "Engine", "InputCore" });
        PrivateDependencyModuleNames.AddRange(new[] { "ProceduralMeshComponent", "Json", "SlateCore", "Sockets" });
    }
}
