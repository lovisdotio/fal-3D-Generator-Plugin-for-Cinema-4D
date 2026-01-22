// Cinema 4D fal.ai 3D Generator Plugin - Dialog Resource
// Note: In Cinema 4D 2025, dialog layouts are typically created programmatically
// This file serves as documentation for the dialog structure

DIALOG DLG_FAL_GENERATOR
{
    NAME DLG_FAL_GENERATOR;
    
    TAB TAB_MAIN
    {
        SELECTION_TABS;
        
        // Text to 3D Tab
        GROUP TAB_TEXT_TO_3D
        {
            NAME TAB_TEXT_TO_3D;
            COLUMNS 1;
            
            GROUP GROUP_TEXT_INPUT
            {
                COLUMNS 1;
                STATICTEXT STATIC_PROMPT_LABEL { NAME STATIC_PROMPT_LABEL; }
                MULTILINEEDITTEXT EDIT_PROMPT { SIZE 400, 100; }
            }
        }
        
        // Image to 3D Tab
        GROUP TAB_IMAGE_TO_3D
        {
            NAME TAB_IMAGE_TO_3D;
            COLUMNS 1;
            
            GROUP GROUP_IMAGE_INPUT
            {
                COLUMNS 3;
                STATICTEXT STATIC_IMAGE_LABEL { NAME STATIC_IMAGE_LABEL; }
                EDITTEXT EDIT_IMAGE_PATH { SIZE 300, 0; }
                BUTTON BTN_BROWSE_IMAGE { NAME BTN_BROWSE_IMAGE; }
            }
            
            // Multi-view options (optional)
            GROUP GROUP_MULTI_VIEW
            {
                COLUMNS 1;
                CHECKBOX CHK_USE_MULTI_VIEW { NAME CHK_USE_MULTI_VIEW; }
                
                GROUP
                {
                    COLUMNS 3;
                    STATICTEXT STATIC_BACK_IMAGE_LABEL { NAME STATIC_BACK_IMAGE_LABEL; }
                    EDITTEXT EDIT_BACK_IMAGE_PATH { SIZE 250, 0; }
                    BUTTON BTN_BROWSE_BACK_IMAGE { NAME BTN_BROWSE_BACK_IMAGE; }
                    
                    STATICTEXT STATIC_LEFT_IMAGE_LABEL { NAME STATIC_LEFT_IMAGE_LABEL; }
                    EDITTEXT EDIT_LEFT_IMAGE_PATH { SIZE 250, 0; }
                    BUTTON BTN_BROWSE_LEFT_IMAGE { NAME BTN_BROWSE_LEFT_IMAGE; }
                    
                    STATICTEXT STATIC_RIGHT_IMAGE_LABEL { NAME STATIC_RIGHT_IMAGE_LABEL; }
                    EDITTEXT EDIT_RIGHT_IMAGE_PATH { SIZE 250, 0; }
                    BUTTON BTN_BROWSE_RIGHT_IMAGE { NAME BTN_BROWSE_RIGHT_IMAGE; }
                }
            }
        }
    }
    
    // Generation Options (shared)
    GROUP GROUP_OPTIONS
    {
        NAME "Generation Options";
        COLUMNS 2;
        BORDERSTYLE BORDER_GROUP_IN;
        
        STATICTEXT STATIC_FACE_COUNT_LABEL { NAME STATIC_FACE_COUNT_LABEL; }
        GROUP
        {
            COLUMNS 2;
            SLIDER SLIDER_FACE_COUNT { SIZE 200, 0; }
            EDITNUMBERARROWS EDIT_FACE_COUNT { SIZE 80, 0; }
        }
        
        STATICTEXT STATIC_GENERATE_TYPE_LABEL { NAME STATIC_GENERATE_TYPE_LABEL; }
        COMBOBOX COMBO_GENERATE_TYPE { SIZE 150, 0; }
        
        STATICTEXT STATIC_POLYGON_TYPE_LABEL { NAME STATIC_POLYGON_TYPE_LABEL; }
        COMBOBOX COMBO_POLYGON_TYPE { SIZE 150, 0; }
        
        STATICTEXT { }
        CHECKBOX CHK_ENABLE_PBR { NAME CHK_ENABLE_PBR; }
    }
    
    // API Settings
    GROUP GROUP_API_SETTINGS
    {
        NAME "API Settings";
        COLUMNS 2;
        BORDERSTYLE BORDER_GROUP_IN;
        
        STATICTEXT STATIC_API_KEY_LABEL { NAME STATIC_API_KEY_LABEL; }
        EDITTEXT EDIT_API_KEY { SIZE 300, 0; }
    }
    
    // Action Buttons
    GROUP GROUP_BUTTONS
    {
        COLUMNS 2;
        SPACE 4, 4;
        
        BUTTON BTN_GENERATE { NAME BTN_GENERATE; SIZE 100, 0; }
        BUTTON BTN_CANCEL { NAME BTN_CANCEL; SIZE 100, 0; }
    }
    
    // Status Area
    GROUP GROUP_STATUS
    {
        COLUMNS 1;
        BORDERSTYLE BORDER_GROUP_IN;
        
        GROUP
        {
            COLUMNS 2;
            STATICTEXT STATIC_STATUS_LABEL { NAME STATIC_STATUS_LABEL; }
            STATICTEXT STATIC_STATUS_TEXT { SIZE 300, 0; }
        }
        
        CUSTOMGUI PROGRESS_BAR { FIT_H; }
    }
}
